---
name: trader-customer-deployment
description: Use when deploying the trader stack to customer PCs.
---

# 고객 PC 배포 (중앙 추론 → 고객 실행기)

이 스킬은 데이터·모델·추론은 내 서버, 고객 PC 에는 얇은 실행기(trader-agent + Creon Plus COM 브리지)만
두는 배포 구조를 다룬다. Creon 자동화 자체는 `creon-cybosplus-trader-agent`, 실주문 안전은
`live-order-path-safety` 를 본다. 여기서는 **배포 계약·업데이트·공개 경로·함정**만 다룬다.

## 1. 형태를 먼저 고정한다

- A 구축형: 고객 PC 에 전부 설치, 운영은 고객. 유지보수 수입 없음.
- B 중앙추론형(권장): 매일 08:30 까지 서버가 추론 → 고객 PC 가 피드를 pull 해서 주문만 한다.
- C 자문형: 구축만. 책임은 작지만 지속 수입이 없다.

B 를 권하는 이유: API 키·쿼터를 고객마다 발급하지 않아도 되고, 모델·전략 수정이 전 고객에 동시 반영되고,
KRX/KIS/DART 재배포 이슈를 피할 수 있고(고객은 신호만 받음), 지원 로그가 한 형식으로 모인다.

## 2. 전제 (환경)

- Creon Plus API 는 Windows COM/OCX → **고객 PC 는 Windows**.
- 32bit 파이썬 = COM 브리지, 64bit 파이썬 = 트레이더 코어. 두 프로세스, 로컬 HTTP 로 통신.
- 크레온 로그인·UAC 승격은 사람 단계다. 설치 1회 + 재부팅 시 로그인 절차를 계약서에 적는다.
- 고객이 하는 일은 가입·비대면 계좌·모의투자 신청·API 신청 4가지로 한정하고 나머지는 운영자가 한다.

## 3. 통신은 pull 전용

고객 PC 가 NAT 뒤에 있으므로 서버→고객 push 는 불가능하다(테일넷 가입이나 WebSocket 상시 연결이 필요).
고객 PC 는 **아웃바운드 443 으로 당겨가는** 방식만 쓴다. 계약 요약(상세: `references/api-contract.md`):

| 메서드 | 경로 | 인증 | 내용 |
|---|---|---|---|
| GET | `/v1/feed?customer_id=` | Bearer | 오늘 피드 + 서버가 정한 limits 주입 |
| GET | `/v1/manifest?channel=` | 서명 | 버전·파일별 sha256 |
| GET | `/v1/pkg/<version>` | 없음 | 번들 zip |
| POST | `/v1/ack` | Bearer | 피드 수신 확인 |
| POST | `/v1/telemetry` | Bearer | 로그 요약·상태 |

- **fail-closed**: 피드 미수신·스키마 불일치면 거래하지 않는다. 네트워크 장애로 주문이 나가는 것보다 안 도는 게 낫다.
- 한도는 서버 `limits` 와 클라이언트 게이트 중 **작은 값**이 적용된다(고객이 로컬 설정을 고쳐도 서버 상한을 못 넘는다).

## 4. 배포 런북

1. 피드 게시: `python3 services/feed_relay/publish_feed.py` — `generated_at` 이 18h 초과거나 후보 0건이면 거부한다.
2. 고객 등록: `add_customer.py --id <id> --base-url <url>` — 토큰은 1회만 표시되고 서버에는 sha256 만 남는다.
3. 릴리스 빌드: `build_release.py --version X.Y.Z --channel stable|beta` — 파일별 sha256 + 번들 sha256 + 서명.
4. 고객 PC 설치: 앱 디렉토리 + `config.json`(base_url/customer_id/token/channel/release_key) + 예약작업
   (08:10 preflight·update, 08:45 feed pull, 08:50 루프 시작, 15:40 telemetry+update).
5. 검증: 공개 URL `/health` 200, 무토큰 401, 토큰 피드 200 + limits, pull 후 `ack/*.jsonl` 행, 업데이트 후 `version.json`.
6. 모의 1~2주 → 실계좌 소액 → 증액. 각 단계 통과 기준을 문서로 남긴다.

자동화·설치 상세: `references/jenkins-orchestration.md`(잡 생성·플러그인·트리거·토큰 처리),
`references/windows-install-kit.md`(PowerShell 인코딩·MinGit ssh·예약작업·preflight),
`references/delivery-pack.md`(납품 문서 팩 — 구축 체크리스트·고객 안내문 1장·바탕화면 중단 버튼).

## 5. 업데이트 안전 규칙

- 다운로드 → 서명·sha 검증 → 스테이징 → 파일별 sha 검증 → 현재 app 백업 → 교체 → 실패 시 롤백.
- 적용 시간은 **장 마감 후 또는 개장 전만**. 장중 업데이트 금지.
- 스키마·최소 버전 핀: 클라이언트가 `feed_schema_version`/`min_client_version` 미충족이면 피드를 거부한다.
- 채널은 stable/beta 로 나누고 파일럿 고객만 beta 에 둔다.

### 5a. 코드 번들도 자동으로 게시한다 — 사람이 버전을 정하면 고객은 구버전을 계속 쓴다

- **게시는 '변경 감지 → patch 버전 +1 → push' 를 크론에 맡긴다.** 수동 `publish --version X.Y.Z` 만 있으면
  코드를 고쳐도 고객 번들은 그대로다(트레이더에 새 게이트를 넣고도 고객은 몇 주 전 코드를 실행). 순서:
  소스(trader_core/runner/bridge + 진입점) 해시 → 배포 저장소 `app/` 해시와 비교 → 다르면 현재 `app/VERSION` 의
  patch +1 로 게시(커밋 `code: vX.Y.Z (N files)` + push) → 같으면 **무음**(빈 커밋 금지). 게시 크론은 고객 sync 보다
  **앞선 시각**(예 08:40 게시 vs 08:45 고객 pull)에 두고, 실패만 경보한다.
- **해시는 '경로:파일해시' 를 정렬해 계산한다 — 읽은 순서대로 누적하면 같은 내용도 매번 '변경됨' 이 된다.**
  소스 수집(`os.walk`/목록)과 번들 수집이 서로 다른 순서로 파일을 읽으므로, 순서 의존 해시는 게시할 때마다
  버전을 올린다(실측: 같은 트리에서 v1.0.4 직후 v1.0.5 가 한 번 더 올라갔다). 파일별 sha 를 모아 `rel:sha` 를
  정렬한 문자열의 해시를 양쪽에 쓰고, 게시 직후 한 번 더 실행해 `unchanged` 가 나오는지로 자체 검증한다.
- **설치는 실행 중 프로세스를 바꾸지 않는다 — 코드 교체 뒤 재기동까지가 한 단위다.** 고객 PC 는 장전 1회 sync 후
  하루 종일 그 프로세스로 매매하므로, `app/` 만 갈아끼우면 새 코드는 다음날에야 적용된다. 설치 직후 재기동하되
  **보유 포지션이 있으면 건너뛴다**(감시 공백 = 손절 미집행). 판정 순서: `/positions` 를 읽어 비었을 때만 재기동,
  브리지 응답이 없으면 재기동하지 않고 사유를 남긴다(둘 다 fail-safe). 재기동 실패는 다음 장전 sync 가 다시 시도한다.
- **루프 기동 배치를 멱등하게 만든다 — 재기동과 08:50 예약 기동이 겹치면 두 프로세스가 같은 계좌에 주문한다.**
  기동 배치 첫 줄에 "이미 `run_market_loop` 프로세스가 있으면 exit 0" 가드를 넣고(Windows: `powershell -NoProfile
  -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*run_market_loop*' }"`), 재기동 배치는
  같은 조건으로 종료 후 3초 대기 → 기동 배치 호출. 설치 스크립트가 이 두 배치와 `config.json` 의 `restart_cmd` 를
  함께 생성해야 신규 고객도 같은 동작을 얻는다(기존 고객은 재설치 또는 config 한 줄 추가).
- **고객 반영 증거는 `app/VERSION` 이 아니라 설치된 `version.json` 과 재기동 로그다.** sync 결과 JSON 에
  `{"code":"installed","version":X,"restart":"done"}` 이 찍히고, 다음 사이클 로그가 새 pid 로 시작해야 완료다.
  두 번째 실행에서 `"code":"unchanged"` 가 나오면 게시·설치가 멱등하다는 증거다.
- **업데이터 자신도 갱신 대상이다 — 설치 시 복사된 사본은 스스로를 바꾸지 않는다.** 설치 스크립트는 `client/sync_feed.py` 를
  고객 루트로 **한 번만** 복사하므로, 이후 저장소의 `client/` 를 고쳐도 고객 PC 는 옛 사본을 계속 실행해 새 기능
  (자동 재기동·새 검증 단계)이 영원히 적용되지 않는다. 동기화 첫 단계에서 저장소 사본과 자기 파일을
  **바이트 비교**(`filecmp.cmp(shallow=False)`)해 다르면 임시 파일로 복사 후 `os.replace` 로 자기 자신을 교체하고,
  **환경변수 플래그를 세워 1회만 재실행**한다(무한 재귀 방지). 검증: 낡은 사본에 마커 한 줄을 넣고 실행해
  `self_update: updated` 가 찍히고 교체 후 저장소 사본과 바이트 동일한지 확인한다. 이 기능이 없는 구버전 고객은
  **최초 1회 수동 교체**(설치 재실행 또는 파일 복사)가 필요하며, 그 구간만은 "자동"이라고 보고하지 않는다.
- **고객이 스스로 멈출 수 있어야 인수된다 — 폴더 탐색을 요구하지 마라.** 킬스위치 파일 경로만 문서에 적으면
  비개발자 고객은 장중에 멈추지 못한다. 설치 스크립트가 바탕화면에 `매매중단.bat`(킬스위치 파일 생성 + 보유는 정상 청산)
  과 `매매재개.bat`(파일 삭제)을 만들고, 안내문의 "멈추는 방법"과 **정확히 같은 이름**으로 맞춘다. 로그아웃을 중단 수단으로
  안내하지 않는다 — 보유 청산까지 멈춘다.

## 4a. git pull 배포 경로 (릴레이 없이 쓰는 두 번째 경로)

터널·서버 없이 **비공개 git 저장소 하나로 피드와 코드를 함께** 배포할 수 있다. 레이아웃:

    deploy/latest.json · deploy/meta.json · deploy/history/YYYY-MM-DD.json   (피드 + sha256)
    app/  VERSION · BUILD_INFO.json + trader-agent 코드              (고객이 실행)
    client/ sync_feed.py · preflight.ps1 · install.ps1              (클라이언트 자신도 git 으로 갱신)

- 고객 PC 는 `git fetch --depth 1 origin main && git reset --hard FETCH_HEAD` 로 맞춘다.
  **`pull` 을 쓰지 않는다** — 고객 저장소는 읽기 전용(deploy key)이라 커밋이 없고, reset 이 충돌·드리프트를 원천 차단한다.
- 피드 검증: `meta.sha256`(파일 바이트) + `generated_at` 이 오늘인지 + `feed_schema_version`. 실패면 파일을 건드리지 않고
  종료코드 1 → 트레이더는 거래하지 않는다(fail-closed).
- 코드 교체: `app/VERSION` 과 설치된 `version.json` 비교 → 스테이징 복사 → 필수 파일(`trader_core/engine.py` 등) 검증
  → 현재 app 백업 → `os.replace` → 실패 시 백업 복원. `config_live.json`·`logs/`·`journal/`·`kill_switch.txt` 는 제외(PRESERVE)한다.
- 게시 측은 내용 해시(`published_at` 제외)로 **같은 내용이면 커밋하지 않는다** — 매일 빈 커밋이 쌓이면 이력이 못 읽게 된다.
- **줄바꿈이 무결성을 깬다**: Windows 체크아웃이 CRLF 로 바꾸면 `sha256` 이 서버와 달라져 고객이 피드를 거부한다.
  저장소에 `* -text` `.gitattributes` 를 두고, 클라이언트는 `core.autocrlf false` 설정 후 이미 오염된 트리를
  `git rm --cached -r -q . && git reset --hard HEAD` 로 **재체크아웃**해야 고친다(설정만 바꿔도 기존 파일은 그대로다).

### 4b. 게시(push)는 발행 크론에 직접 넣는다 — 로컬 발행과 원격 게시는 다른 단계다

- 발행 래퍼가 로컬 JSON 만 갱신하고 게시를 Jenkins 잡에만 맡기면, 젠킨스가 로그인·기동 문제로 멈춘 동안
  고객은 **옛 피드를 계속 받는다**. 증상 3종을 같이 본다: 로컬 `data/feed/screener_latest.json` 은 오늘자인데
  `git log origin/main -1` 은 며칠 전 커밋, 게시 저장소 작업트리에 `deploy/latest.json` 이 **modified 로 방치**,
  발행 로그에 게시 단계 자체가 없음.
- 처방: 발행 스크립트에서 발행 성공 직후 게시 스크립트를 **직접 호출**하고 rc 를 로그에 남긴다. 게시 실패가
  로컬 발행을 실패로 만들지는 않게 분리한다(고객 경로 실패는 별도 경보 대상).
- 검증은 **원격 head 실측**: `git fetch && git log origin/main -1 --format='%h %ad %s'` 가 오늘 피드 커밋인지,
  `sha256sum deploy/latest.json` 이 배포본과 같은지. "게시했다"는 로컬 커밋만으로 말하지 않는다.
- **생산자에 새 컨텍스트 키를 넣어도 "오늘 발행본"에는 없다 — 고객은 다음 예약 발행부터 받는다.**
  피드에 시장확률·미장신호 같은 블록을 추가하면 로컬 생성기와 배포 저장소의 마지막 발행본이 다르므로,
  "지금 반영됐나"를 코드나 생성기 출력으로 답하지 말고 **배포 저장소의 발행본을 열어 키 존재를 확인**한다
  (`python3 -c "import json;d=json.load(open('deploy/latest.json'));print('market_probability' in d)"`).
  확인이 필요하면 라이브 피드를 덮어쓰지 말고 **임시 경로로 한 번 발행**해(`--output /tmp/feed_check.json`)
  키·값을 찍고 지운다 — 장중에 라이브 피드를 재발행하면 `generated_at` 이 바뀌어 고객 신선도 게이트와
  하루 통계가 흔들린다. 보고는 "코드 반영됨 / 데이터는 다음 발행(시각)부터" 로 나눠 쓴다.

### 4c. 고객 PC 는 저장소 하나만, 계정은 필요 없다

- 고객에게 필요한 것은 **피드+코드가 같이 들어 있는 배포 저장소 하나**(`deploy/` 피드 + `app/` 실행 코드)다.
  개발용 리포(예: trader-agent)를 함께 클론하게 하면 코드가 두 벌이 되어 어느 쪽이 도는지 불분명해진다.
- 고객 **GitHub 계정은 필요 없다**: 읽기 전용 **deploy key**(고객이 만든 SSH 공개키를 저장소 Settings → Deploy keys 에
  등록)로 `fetch` 가 된다. 고객 1명당 키 1개, 반드시 읽기 전용 체크, 회수는 키 삭제. 고객이 늘거나 고객이 직접
  이슈·업데이트를 봐야 하면 계정+초대(collaborator)로 옮긴다.
- **클론·pull 만으로 "데이터가 전달됐다"를 증명할 수 없다**: 클라이언트가 ack 를 보내지 않으면 수신 여부는
  고객 로그(`logs/sync_feed.log`)에만 남는다. 동기화 성공 시 `{customer_id, feed_generated_at, commit, version}`
  를 릴레이 `POST /v1/ack` 로 보내고, 서버측 검사기가 **오늘 발행분 ack 누락**을 판정해 경보하게 만든다.
  ack 가 없으면 보고에 "전달 확인 불가"로 적는다.

## 6. 보안 (사고 방지)

- **서명키를 전 고객이 공유하면 고객 1명이 전 고객용 악성 업데이트를 서명할 수 있다 — CRITICAL 이다.**
  고객 config 에는 **고객별 파생 키**만 넣는다: `key_c = HMAC-SHA256(master, "release:<customer_id>")`.
  마스터는 서버에만 두고, 서버가 `/v1/manifest` 를 요청 고객의 파생 키로 서명해 내려준다(manifest 도 Bearer 인증 필수).
  회귀 테스트로 **다른 고객 키로는 검증이 실패**하는지 고정한다.
- 파생 키도 대칭(HMAC)이다. 상용 전 Ed25519 로 올려 **개인키는 서버에만**, 공개키를 클라이언트에 고정한다.
- 고객 토큰은 서버에 sha256 만 저장하고 발급 시 1회만 표시한다. `.env`·서명키·고객 데이터는 `.gitignore` 에 넣는다.
- 텔레메트리는 계좌번호 패턴을 마스킹하고 집계 수치만 보낸다. 원격 지원은 고객 동의 하 임시 경로만.

## 7. 공개 경로 선택

| 방식 | 추가 필요 | 비용 | 특징 |
|---|---|---|---|
| Cloudflare 빠른 터널 | 없음 | 무료 | 파일럿용. **재시작마다 URL 변경** → 고객 설정 깨짐 |
| Tailscale Funnel | 없음 | 무료 | 고정 ts.net 주소, 도메인 불필요. 파일럿~초기 상용 |
| Cloudflare Tunnel | 도메인 | 연 1~2만원 | 고정 커스텀 도메인, 상용 권장 |
| VPS/오브젝트스토리지 pull | VPS·버킷 | 월 수천원 | 홈서버 다운과 분리. 고객 늘면 이 구조로 |

홈 서버(WSL)에 고객 트래픽을 직접 물리지 않는다. 이 박스는 OOM 으로 죽은 이력이 있다.
상용은 서버가 생성만 하고 버킷/VPS 로 올리는 분리가 정석이다.

## 8. 함정 (반드시)

- 스테이징 디렉토리를 **대상 app 과 같은 부모/볼륨** 아래에 만든다: `os.replace` 는 파일시스템을 넘으면
  EXDEV 로 실패하고, 목적지 부모가 없으면 FileNotFoundError 로 실패한다(`/tmp` → `C:` 같은 조합이 대표 사례).
- 릴레이 서버는 `customers.json`/`channels.json` 을 **요청마다 mtime 비교로 재로드**한다. 시작 시 캐시하면
  고객 추가·새 릴리스가 404 로 보인다.
- 공개 URL 검증은 DNS 를 믿지 않는다. 로컬 리졸버가 막히면 터널이 정상이어도 000 이 뜬다.
  DoH 로 IP 를 얻어 `curl --resolve <host>:443:<ip>` 로 확인한다.- 코드 변경 후 `curl` 검증은 `--noproxy '*'` 를 붙인다: 셸 프록시가 로컬 호출을 502 로 오탐시킨다.
- 고객 PC 가 KRX/DART/KIS 를 직접 호출하게 만들지 않는다: 약관 재배포 + 키·쿼터 관리 폭증.
- 자동매매 프로그램 제공/운용은 자문·일임 규제와 맞닿는다. **소프트웨어 라이선스 vs 운용 서비스** 를 먼저 정하고
  계약서에 손실 미보장·책임 한도·데이터 사용 범위를 넣은 뒤 변호사 검토를 받는다.

## 9. 완료 증거 체크리스트

- [ ] 공개 URL `/health` 200 + 무토큰 401 + 토큰 피드 200(limits 주입 확인)
- [ ] 번들 서명·sha 검증 통과, 클라이언트 적용 후 `version.json` 생성
- [ ] 피드 pull 성공 후 서버에 `ack/<날짜>.jsonl` 행
- [ ] 원격 head 가 오늘 피드 커밋(`git log origin/main -1`)이고 `deploy/latest.json` 이 미커밋 상태로 남아 있지 않음
- [ ] 텔레메트리 저장 파일(계좌번호 마스킹 확인)
- [ ] 장중 업데이트 금지·fail-closed 를 테스트로 고정
- [ ] 남은 점(공개 경로 안정성, 설치 키트, 서명 강도)을 보고에 적었다
