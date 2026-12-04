# KIS 읽기 전용 브리지 (브로커 전환 1단계)

COM/HTS 브로커를 KIS REST+WebSocket 으로 옮길 때 **첫 단계는 주문이 아니라 조회**다.
이 문서는 "같은 계약을 말하는 읽기 전용 어댑터"를 만들고 기존 브로커와 수치를 대조하는 방법과,
KIS 응답을 트레이더가 이미 쓰는 필드 이름으로 옮기는 매핑을 담는다.

## 1. 계약을 먼저 읽고 그대로 구현한다

라이브 루프가 로컬 브리지와 말하는 계약이 곧 어댑터의 스펙이다. 실측 계약(12개):

```
/health /balance /positions /orders /daily_pnl /quotes /subscribe /unsubscribe
/order /cancel /rank /shutdown
```

- 1단계에서는 **읽기 5개만** 구현한다: `/health /quotes /balance /positions /daily_pnl`.
- `/rank` 는 COM 전용 랭킹 기능이다 — KIS 에는 거래량순위(`quotations/volume-rank`)가 있으니 필요해질 때 대체하고,
  랭킹 스크리너를 쓰지 않는 구성이면 비워 둔다.
- `/subscribe`·무인자 `/quotes`(실시간 캐시)는 WebSocket 단계다. 그 전까지는 빈 결과 + 안내 문구를 돌려주고
  `null` 로 두지 않는다.

## 2. 읽기 전용을 기계적으로 보증한다

"아직 안 붙였다"는 보장이 아니다. 패키지에 주문 코드가 **없다는 사실을 테스트가 검사**하게 한다.

- 라우팅 표(`ROUTES`)에 `order`/`cancel`/`rvsecncl` 문자열이 없음을 assert.
- 패키지 소스 전체에 `TTTC0802U` `TTTC0801U` `TTTC0803U` `VTTC0802U` `VTTC0801U` `VTTC0803U` 가
  없음을 assert(주문 TR ID 부재 = 주문 경로 부재).

이 두 검사가 있으면 "조회만 붙였다"는 보고가 코드로 증명된다. 나중에 2단계에서 주문을 붙일 때 그 테스트가
빨개지는 것이 곧 의도적 변경의 신호다.

## 3. KIS 응답 → 트레이더 필드 매핑 (실측)

**현재가** `FHKST01010100` (`FID_COND_MRKT_DIV_CODE=J`, `FID_INPUT_ISCD=<6자리>`):

| 브리지 키 | KIS output |
|--|--|
| `price`, `current` | `stck_prpr` |
| `high`, `day_high` | `stck_hgpr` |
| `low` | `stck_lwpr` |
| `open`, `day_open` | `stck_oprc` |
| `prev_close` | `stck_prdy_clpr` (없으면 `stck_sdpr`) |
| `volume` | `acml_vol` |
| `diff` | `prdy_vrss` |
| `change_pct` | `prdy_ctrt` |

- **종목명은 이 응답에 없다.** `hts_kor_isnm` 은 오지 않고 `bstp_kor_isnm`(업종명, 예: `전기·전자`)만 있다 —
  이름은 피드·저널에서 가져오고, 빈 문자열을 그대로 둔다(업종명을 종목명으로 쓰면 조용한 오표기).
- 값은 전부 문자열이고 콤마가 섞일 수 있다 → `int(float(str(v).replace(",", "")))`.

**잔고** `TTTC8434R` (`inquire-balance`, `CANO`+`ACNT_PRDT_CD`+`INQR_DVSN=02` 등 고정 쿼리):

| 브리지 키 | KIS |
|--|--|
| `equity` | `output2[0].tot_evlu_amt` (총평가 = 주식 + 현금) |
| `d2_deposit` | `output2[0].dnca_tot_amt` |
| `positions_count` | `output1` 중 `hldg_qty > 0` 행 수 |
| 보유 행 | `pdno`, `prdt_name`, `hldg_qty`, `pchs_avg_pric`, `prpr`, `evlu_pfls_amt` |

- COM 브리지의 "현금"은 D+2 결제 기준이라 KIS 예수금과 며칠 차이로 어긋난다. **판정 기준은 equity** 로 하고
  현금 차이는 각주로 남긴다.
- **equity 가 비현실적으로 작으면 계좌가 다르다.** 실측: 검증에 쓴 실계좌가 `equity 4` / 보유 0 으로 나왔고,
  크레온으로 매매하던 계좌는 다른 번호였다. 숫자가 이상하면 코드를 의심하기 전에 "이 계좌가 매매 계좌인지"를
  먼저 확인하고, 크레온/HTS 화면의 계좌번호를 받아 대조한다.
- `/daily_pnl` 은 체결 내역(`TTTC8001R`, `inquire-daily-ccld`)만으로 만들 수 있다. 실현손익은 체결 행에 매수단가가
  없어 계산되지 않으므로 **`realized_pnl: null` + `partial: true`** 로 표기한다 — 그럴듯한 0 을 넣지 않는다.

## 4. 인증·유량 설계 (실측 근거)

- 토큰 24h 유효, 발급 1분 1회(`EGW00133`). **캐시 파일에 base_url 지문(fingerprint)을 함께 저장**해
  실전/모의 토큰이 서로 덮어쓰이지 않게 한다. 23h 지나면 재발급, 발급 실패 시 60초 쿨다운.
- 실전 초당 20건 → 기본 상한 **15건/초**로 스스로 제한하고 모든 호출을 직렬화한다.
- 종목별 조회는 **실패를 격리**한다: 한 종목 오류가 전체 응답을 죽이지 않도록 `errors` 사전에 사유를 담고
  나머지를 정상 반환한다.
- 셸에 `HTTP_PROXY` 가 있으면 로컬·외부 호출이 502 로 오탐된다 → `urllib.request.ProxyHandler({})` 오프너 사용.
  검증 curl 도 `--noproxy '*'`.

## 5. 검증 사다리

1. `GET /health` → `ok:true, readonly:true`, 계좌·도메인 표기. 자격증명 없으면 `ok:false, reason:no_credentials`.
2. `GET /balance` → equity·예수금·보유 수가 기존 브로커와 같은 자릿수인지.
3. `GET /positions` → 보유 종목 코드·수량·평단 대조.
4. `GET /quotes?codes=...` → 현재가·고가·저가·시가·전일종가·등락률. 장 마감 후에도 값이 오는지(마지막 체결 기준) 확인.
5. 두 브리지를 나란히 띄우고 **필드별 차이표**를 만든다(`tools/compare_bridges.py` 형태): 잔고는 상대오차 0.01% 이내,
   시세는 필드별 최대 오차와 그 필드를 출력. 차이가 있으면 어느 필드가 얼마나 다른지 먼저 보여주고 원인을 판단한다.

전 구간 통과 조건: 시세 오차 0건 · equity 일치 · 3일 무중단. 그 뒤에 2단계(모의 주문)로 간다.

## 6. 이 단계에서 하지 말 것

- 주문·정정·취소를 "나중에 쓸 것 같아서" 미리 넣지 않는다(검증 중 오발주 위험).
- COM 브리지를 끄지 않는다 — 대조와 폴백 양쪽에 필요하다. 포트를 분리(8100 / 8200)해 동시 기동한다.
- 모의 계좌가 준비되지 않았으면 **실전 계좌의 읽기 전용 검증부터** 진행한다(리스크 0, 전환 준비는 그대로 진척).
