# KIS 실시간(웹소켓) 수집 — 접속·구독·파싱·저장

장중 시세·호가를 쌓아 "돌파 순간"·호가 불균형 같은 미시구조를 측정하려면 REST 폴링이 아니라
웹소켓이 필요하다. 외부 패키지 없이 표준 라이브러리(`socket`+`ssl`)로도 충분히 구현된다.

## 1. 접속 승인키(approval_key)

```
POST {base}/oauth2/Approval   body {grant_type:"client_credentials", appkey, secretkey}
→ {"approval_key": "..."}      // 24시간 유효, REST 토큰과 별개
```

- 본문 키 이름이 **`secretkey`** 다(토큰 발급은 `appsecret`). 섞어 쓰면 400/거부.
- 실전/모의 도메인이 다르므로 캐시 파일에 `base_url` 을 함께 저장하고, 도메인이 다르면 재발급한다.
- 접속 URL: 실전 `ws://ops.koreainvestment.com:21000`, 모의 `ws://openapivts.koreainvestment.com:31000`.

## 2. 구독 요청 형식

```json
{"header": {"approval_key": "<key>", "custtype": "P", "tr_type": "1", "content-type": "utf-8"},
 "body": {"input": {"tr_id": "H0STCNT0", "tr_key": "005930"}}}
```

- `tr_type`: `1`=등록, `2`=해지.
- 응답은 JSON: `header.tr_id`, `body.rt_cd`, `body.msg1`. 성공이면 `rt_cd=0`, `msg1="SUBSCRIBE SUCCESS"`.
  **장 마감 후에도 등록 응답은 정상으로 온다** — 데이터가 0건인 것과 구독 실패를 구분할 수 있다.
  (실측: 토요일 16:41 KST 에 체결·호가 둘 다 SUBSCRIBE SUCCESS, 수신 0건)
- 등록 한도가 있다(계좌 등급별, 실무적으로 40건 안팎). 시세+호가를 함께 걸면 종목당 2건이므로
  **종목 수 상한을 20 안팎으로 잡고**, 후보 유니버스는 매일 새로 생성한다.

## 3. TR ID

| TR | 내용 | 비고 |
|--|--|--|
| `H0STCNT0` | 국내주식 실시간 체결가 | 실전·모의 동일 |
| `H0STASP0` | 국내주식 실시간 호가(10단) | 실전·모의 동일 |
| `H0STCNI0` | 주문·체결 통보 | **실전** |
| `H0STCNI9` | 주문·체결 통보 | **모의** |

## 4. 메시지 형식과 파싱

```
암호화여부|TR_ID|건수|본문        본문은 '^' 구분 필드
예: 0|H0STCNT0|001|005930^093012^71000^2^...
```

- `건수`가 2 이상이면 본문이 **필드 묶음의 반복**이다. `len(fields)//count` 로 잘라 묶음마다 파싱한다.
- 체결(H0STCNT0) 주요 인덱스(0-base): 0 코드, 1 체결시각(HHMMSS), 2 현재가, 5 등락률,
  7 시가, 8 고가, 9 저가, 10 매도1호가, 11 매수1호가, 12 체결량, 13 누적거래량, 14 누적거래대금, 18 체결강도.
- 호가(H0STASP0): 0 코드, 1 시각, 2~11 매도호가1~10, 12~21 매수호가1~10, 22~31 매도잔량, 32~41 매수잔량,
  42 총매도잔량, 43 총매수잔량. **잔량으로 호가 불균형 `(매수−매도)/합` 을 바로 만들 수 있다.**
- 필드 수는 TR·버전마다 늘어날 수 있으므로 **인덱스 접근은 범위 검사 헬퍼를 거치게** 한다
  (`chunk[i] if i < len(chunk) else ""`). 14개짜리 테스트 픽스처에서 18번 인덱스를 직접 읽으면 IndexError 로 죽는다.

## 5. 체결통보는 AES-256-CBC 로 온다

```
키  = 앱시크릿 문자열의 앞 32바이트(utf-8)
IV  = 앱시크릿 문자열의 뒤 16바이트
본문 = base64 디코드 → AES-CBC 복호화 → PKCS7 패딩 제거 → '^' 구분 필드
```

- `cryptography` 패키지가 이미 있으면 그것으로 충분하다(`Cipher(algorithms.AES(key), modes.CBC(iv))`).
- 필드 순서는 문서·버전에 따라 흔들리므로 **원문(`raw`)을 항상 함께 저장**하고, 주문번호·체결수량·체결단가만
  위치로 뽑되 종목코드는 "6~10자리 숫자 필드의 끝 6자리" 같은 규칙으로 찾는다.
- 평문 예: `고객ID^계좌^주문번호^원주문번호^매도매수^정정구분^...^주문수량^주문가격^체결수량^체결단가^체결시각^거부여부^...`

## 6. 저장 스키마 (Postgres)

```sql
rt_ticks(stock_code, trade_date, time, price, volume, acml_volume, change_pct, ask1, bid1, ts)
  primary key (stock_code, trade_date, time, price)
rt_hoga (stock_code, trade_date, time, asks[], bids[], ask_qty[], bid_qty[], imbalance, ts)
  primary key (stock_code, trade_date, time)
```

- 초당 수백 건이 들어오므로 **2초 단위 배치 insert + `on conflict do nothing`**(재기동·재구독 중복 방지).
- 장 마감 후 Parquet 로 옮기는 배치는 별도 단계로 두고, 실시간 경로는 DB 쓰기만 책임진다.

## 7. 운용 (크론)

```
08:45  후보 유니버스 파일 생성 (오늘 단타 후보 상위 N + 보유 종목)
08:50  수집기 기동: --codes-file <file> --minutes 410 --exec   (15:40 자동 종료)
```

- 유니버스가 비면 수집기는 즉시 종료하고 그 사실을 로그에 남긴다(조용한 0건 방지).
- `--probe` 모드로 **구독 응답까지만** 확인하고 끝내는 경로를 둔다 — 장 마감·주말에 배선을 검증할 수 있는 유일한 방법이다.

## 8. 함정

- **과거 분봉은 웹소켓으로도 소급되지 않는다.** 실시간 수집은 "오늘부터 쌓기"이고, 과거 검증은 일봉 스케일로
  대체하거나(원칙의 스케일이 달라짐을 명시) 전진 수집 기간을 기다린다.
- 프록시가 걸린 셸에서 REST 승인 호출은 `ProxyHandler({})` 로 우회한다(웹소켓은 직접 연결이라 무관).
- 서버가 연결을 닫으면(`recv` → None) 재접속 루프를 두되, 재접속 시 **구독을 다시 보내야** 한다(등록은 세션 단위).
