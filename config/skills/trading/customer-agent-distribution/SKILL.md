---
name: customer-agent-distribution
description: "Use when shipping data/code to customer PCs via git."
---

# 고객 PC 배포(피드 + 코드) — git pull 경로

중앙 서버가 데이터·모델·추론을 담당하고, 고객 PC에는 실행기(trader-agent + 브로커 브리지)만 두는 구조의 배포 규칙.
전송로는 **비공개 git 저장소 하나**(피드 + 코드 + 클라이언트 스크립트)로 통일한다 — 터널·오브젝트스토리지보다
가용성·버전관리·감사가 쉽고, 고객 PC는 아웃바운드 HTTPS/SSH만 쓰면 된다.

## 저장소 레이아웃 (한 저장소에 세 층)

    deploy/latest.json        오늘의 피드(후보·국면·지수)   deploy/meta.json  sha256·content_sha256·게시시각
    deploy/history/YYYY-MM-DD.json
    app/                      실행기 코드 번들 + app/VERSION(설치 판정 기준)
    client/                   sync_feed.py·preflight.ps1·install.ps1 (클라이언트도 git으로 갱신)
    .gitattributes            `* -text`  ← 체크아웃 줄바꿈 변환 금지

## 게시(서버) 불변식

1. **게시 전 검증**: `generated_at` 신선도(기본 18h), 후보 합계 1건 이상. 실패하면 커밋하지 않고 종료코드 1 —
   고객은 fail-closed 이므로 "게시 안 됨"이 곧 "오늘 거래 없음"이다.
2. **멱등**: 내용 해시(`content_sha256`, `published_at` 제외)를 meta에 남기고 같으면 커밋을 건너뛴다.
   게시 시각을 매번 갱신하면 하루에도 수십 커밋이 쌓인다.
3. `latest.json`은 tmp 파일 + `os.replace`로 원자 교체(읽는 쪽이 반쪽 JSON을 보지 않게).
4. 서버가 게시에 실패해도 호스트 크론 백업 경로를 하나 남긴다(멱등이므로 중복 실행이 안전).

## 고객측 동기화 불변식

1. **`git pull` 대신 `fetch --depth 1` + `reset --hard FETCH_HEAD`**. 고객 PC는 읽기 전용 deploy key만 갖고
   커밋하지 않으므로 병합·충돌 자체를 만들지 않는다.
2. **줄바꿈**: Windows 체크아웃이 CRLF로 바꾸면 `meta.sha256`(바이트 기준)와 불일치한다.
   `core.autocrlf false` + `* -text`를 먼저 적용하고, 이미 CRLF로 받아둔 트리는 `git rm --cached -r . && git reset --hard`
   로 재체크아웃한다. `deploy/meta.json`에 `\r`이 있으면 자동 복구하도록 클라이언트에 넣는다.
3. 피드 검증: sha256 → `feed_schema_version` → 신선도. 하나라도 실패하면 **피드 파일을 건드리지 않고** 종료코드 1.
4. 코드 교체: `app/VERSION` 비교 → 스테이징 복사 → 필수 파일 확인 → 백업 → 스왑 → `version.json` 기록.
   실패 시 자동 롤백. **보존 목록**(`config_live.json`, `logs/`, `journal/`, `data/`, `kill_switch.txt`)은 덮어쓰지 않는다.
5. 백업 디렉터리는 설치 디렉터리 **밖**에 만든다(안에 만들면 다음 교체에서 고객 데이터가 같이 지워진다).
6. 업데이트는 장외 시각(장전 또는 마감 후)에만. 장중 자동 업데이트는 만들지 않는다.

## 자동 업데이트 사슬 — 설치 후 사람 손 없이 갱신되게 만드는 4개 고리

1. **업데이터 자신도 갱신 대상이다.** `sync_feed.py` 는 설치 시 한 번 복사되므로, 그 사본이 낡으면 이후 배포하는
   어떤 개선(자동 재기동·검증 항목)도 고객 PC에 영원히 도달하지 않는다. 저장소 동기화 직후
   `client/sync_feed.py` 와 자기 자신을 바이트 비교(`filecmp`)해 다르면 `.new` 로 복사 후 `os.replace` 하고,
   **환경변수 가드**(`SYNC_SELF_UPDATED=1`)를 걸어 한 번만 재실행한다(가드 없으면 무한 재귀).
   기존 고객은 이 코드가 없으므로 **최초 1회 수동 교체**가 필요하다 — 납품 체크리스트에 그 한 줄을 넣지 않으면
   "자동 업데이트 된다"는 보고가 거짓이 된다.
2. **코드를 갈아끼워도 실행 중인 프로세스는 구버전이다 — 재기동은 설치 직후, 보유 0일 때만.**
   파일 스왑은 다음 기동부터 적용되므로, 장전 sync 후 재기동하지 않으면 그날 하루가 옛 코드로 돈다.
   재기동 함수는 (a) `/positions` 조회 → 보유 있으면 **skip**(감시 공백 방지, 다음 장전 재시도),
   (b) 브리지 응답 불가면 **skip**(확인 못 하면 건드리지 않는다), (c) 통과하면 재기동 명령 실행, (d) 결과를
   `restart: done|skipped_positions|skipped_bridge|no_cmd` 로 상태에 남긴다. 재기동은 **코드가 실제로 바뀐
   경우에만**(설치 결과 `installed`) 호출한다 — 매일 재기동하면 무의미한 공백만 생긴다.
3. **시작 스크립트는 멱등이어야 한다.** 08:45 sync 재기동과 08:50 예약 기동이 겹치면 루프가 두 개 뜬다.
   `loop_start.bat` 첫 줄에 실행 중 프로세스(`CommandLine like '*run_market_loop*'`)가 있으면 `exit /b 0`
   가드를 둔다. 재기동 배치도 같은 가드를 통과시켜(start 호출) 한 곳에서만 프로세스를 만들게 한다.
4. **게시는 해시 비교로 자동화하되, 해시는 파일 순서에 독립적으로 계산한다.** 소스 집합과 `app/` 번들을
   `rel:sha256` 문자열로 만들어 **정렬한 뒤** 합성 해시를 낸다. 읽는 순서(collect vs os.walk)에 의존하면 내용이
   같아도 매번 "변경됨"으로 판정되어 연속 두 번 버전이 올라간다(실측: 바이트 동일한데 1.0.4 → 1.0.5).
   변경 없으면 **무음 종료**(no_agent 크론은 빈 stdout 이면 알림을 보내지 않는다), 변경 시 patch 버전만 +1,
   실패만 알림. 게시 잡은 고객 sync **앞** 시간대에 둔다.

자동/수동 경계는 문서에 못박는다: 자동 = 피드·코드·업데이터·재기동 / 수동 = 최초 설치, `config_live.json`
(계좌·자본·위험 파라미터), 브로커 로그인. 이 3개를 "자동"으로 뭉뚱그리면 고객이 로그인을 빼먹고
"프로그램이 안 된다"고 연락한다.

## 원격 진단 번들 — 지원 전화를 줄이는 읽기 전용 도구

장애 문의의 절반은 "화면 보여주세요" 왕복이다. 고객이 더블클릭 한 번으로 zip 을 만들어 보내게 한다.

- **읽기 전용**: 매매·설정 변경·프로세스 중지 금지. 실행 중에 돌려도 안전해야 고객이 언제든 쓸 수 있다.
- 수집: 시스템(OS·PS 버전·RAM·디스크·타임존) / 구성요소(파이썬 2종 버전·비트, git, 브로커 프로세스) /
  버전(`app/version.json`·`app/VERSION`·설정) / 피드 상태(`sync_state.json`) / 브리지(`/health` `/balance`
  `/positions` `/orders`) / 예약작업 / 프로세스 / 로그 tail / 오늘 매매 요약 / **자동 판정 summary**.
- **마스킹은 수집 단계에서**: `password|secret|token|api_key|account` 키, 계좌번호(8-2-6)·주민번호·휴대전화
  패턴을 `***` 로 치환한 뒤 파일로 쓴다(원문을 임시파일에 남기지 않는다).
- **판정은 시간대를 알아야 한다**: "루프 미실행"은 장외(예: 08:50~15:35 밖)면 정상이다. 장중일 때만 경고로
  올리고, 장외면 `loop_status.txt` 에 "정상"으로 적는다. 이 구분이 없으면 매일 저녁 오탐이 쌓여 도구가 무시된다.
- **수집은 스코프를 좁힌다**: `schtasks /query /fo LIST /v` 전체 덤프는 수십~수백 KB 다(실측 81KB).
  감시 대상 작업명만 `/tn` 으로 조회한다. 로그는 `-Tail` 로 상한을 둔다(예: loop 500 / sync 300 / 마감 200).
- 임시 헬퍼(저널 조회용 `.py` 등)는 압축 전에 삭제한다 — 진단 번들에 실행 파일이 섞이면 고객이 의심한다.

## 납품 문서 3종을 코드와 함께 버전관리한다

배포 저장소 `docs/` 에 ①출장 구축 체크리스트(사전준비·설치·검증 7항목·인수·장애 대응표·회수) ②고객 안내문 1장
(매일 할 일 2개, 중단 방법, 정상/이상 신호, 손실 고지) ③견적·계약 템플릿(서비스 범위·가격 산출 근거·책임 한계
조항·위험 파라미터 합의서)을 두고 README 에 링크한다. 계약서에는 "소프트웨어 설치·유지보수"로 범위를 고정하고
**책임 상한(월 수령액)** 과 **검수 기준(체크리스트 통과 + 3영업일 치명결함 0건)** 을 명시한다 — 이 두 조항이
없으면 장애 한 번에 매출 전부를 배상하게 된다. 고객이 폴더를 뒤지지 않도록 **바탕화면 중단/재개 배치**를
설치 스크립트가 만들고, 안내문의 문구를 그 배치 이름과 일치시킨다(문서와 동작이 어긋나면 지원 전화가 늘어난다).

## 서명 — 고객별 파생 키 (절대 공유 키를 고객에게 주지 말 것)

공유 HMAC 서명키를 고객 config에 넣으면 **고객 1명이 전 고객용 악성 업데이트를 서명**할 수 있다(설계 결함).

- 마스터 시크릿은 서버에만(`data/feed_relay/release_key.txt`, gitignore, 0600).
- 고객 키 = `HMAC-SHA256(master, "release:<customer_id>")`. 고객 config에는 이 파생 키만 넣는다.
- manifest는 **고객별로 서버가 서명**해 내려준다: `/v1/manifest?channel=&customer_id=` 는 Bearer 토큰 필수.
- 검증 테스트를 둘 것: 고객 A의 키로 서명된 manifest를 고객 B 키로 검증하면 **False**, 토큰 없이 요청하면 **401**.
- git 경로는 저장소 읽기 권한이 곧 신뢰다(파일별 sha는 meta로 확인). 릴레이 경로와 git 경로의 신뢰 모델을 문서에 구분해 적는다.

## Windows 설치 키트 — PowerShell 5.1 함정

- **`.ps1`은 UTF-8 BOM으로 저장**한다. BOM이 없으면 5.1이 CP949로 읽어 한국어 문자열에서 파서 오류가 터진다.
- `Get-Content -Raw`는 UTF-8을 ANSI로 읽는다 → 항상 `-Encoding UTF8`. JSON 파싱 실패의 절반이 이것이다.
- `Set-Content -Encoding UTF8`은 **BOM을 붙여** config.json을 망친다 → `[System.IO.File]::WriteAllText($path,$json,(New-Object System.Text.UTF8Encoding($false)))`.
  파이썬 로더는 `encoding="utf-8-sig"`로 읽게 한다(둘 다 방어).
- PS 5.1은 네이티브 명령에 빈 문자열 인자를 넘기지 못한다(`ssh-keygen -N ""`이 사라져 실패) →
  `Start-Process -ArgumentList '-q -t ed25519 -N "" -C "..." -f "..."' -Wait -NoNewWindow` 로 넘긴다.
- **MinGit에는 OpenSSH가 없다**(`/usr/bin/ssh: Permission denied`) → `core.sshCommand`에
  `C:/WINDOWS/System32/OpenSSH/ssh.exe` 같은 **절대경로+정방향 슬래시**로 지정한다. 역슬래시는 셸을 거치며 깨진다.
- 설치 스크립트는 멱등해야 한다(deploy key 미등록으로 clone 실패 → 등록 후 재실행하면 이어서 진행).
  리허설 1회(sync)를 설치 단계에 넣어 실패 지점을 설치 시점에 노출한다.
- 제거 스크립트의 프로세스 종료는 **설치 경로로 스코프**한다(`CommandLine -like "*$Root*"`).
  `*run_bridge*` 같은 이름 매칭은 개발 PC에서 실제 운영 브리지까지 죽인다.
- **다중 행 파이프라인·`if` 식 대입은 5.1에서도 파서를 깨뜨릴 수 있으니 단순 형태로 쓴다.**
  `$x = if (...) {..} else {..}` 대신 먼저 기본값을 두고 `if` 블록에서 재대입하고, 조건 분기는
  `$( )` 하위식 대신 문장으로 푼다. 파서 오류 메시지는 엉뚱한 줄(예: `-match "a|b"`)을 가리키므로
  **BOM 여부와 함께** 의심한다 — BOM 없는 UTF-8은 한국어 문자열을 CP949로 읽어 같은 증상을 낸다.
- **고객이 스스로 멈출 수단을 바탕화면에 만든다**: `매매중단.bat`(킬스위치 파일 생성) / `매매재개.bat`(삭제).
  폴더 안의 파일을 찾아 만들라고 안내하면 실제로는 안 지켜진다. 배치는 절대경로로 압축해 데스크톱에 쓰고,
  생성 실패는 경고만 남기고 설치를 계속한다.

## Jenkins를 게시기로 쓸 때

- 잡 정의에 JCasC `jobs:`를 쓰려면 job-dsl 플러그인이 필요하다 — 없으면 `No configurator found for root element: jobs`로 부팅 실패.
  대신 `init.groovy.d/create_jobs.groovy`로 `WorkflowJob`을 만든다(파이프라인 스크립트는 `readFileFromWorkspace`로 읽어 재기동 시 갱신).
- `options { timestamps() }`는 timestamper 플러그인 필요 → 없으면 파이프라인 컴파일 실패.
- `sh` 스텝은 작업 디렉터리의 **형제** `<dir>@tmp`를 만든다 → 마운트한 경로의 **부모**가 jenkins uid로 쓰기 가능해야 한다
  (Dockerfile에서 `mkdir -p /work && chown jenkins /work`).
- 파이프라인은 컨테이너 안에서 돌므로 **python3를 이미지에 넣는다**(`FROM jenkins/jenkins:lts-jdk17` + `apt-get install python3`).
- 파라미터 잡은 `/build`가 아니라 **`/buildWithParameters`** + crumb + 쿠키로 트리거한다(400/403의 원인).
- `set -u` + 빈 환경변수 조합은 실패한다 → 분기 값은 `withEnv`로 넘기거나 Groovy 문자열에서 조건부로 조립한다.
- 플러그인 다운로드가 수십 KB/s로 느릴 수 있다(수십 분) — 부트스트랩 스크립트로 분리하고 진행을 로그에 남긴다.

## 설치 후 검증(고객 PC)

1. `preflight`: config·git·repo HEAD·피드 신선도·sync_state·코드 버전(설치본=저장소)·브리지 헬스·디스크, 실패 항목만 차단 사유로 출력.
2. 서버에서 `VERSION`을 올려 게시 → 고객 PC에서 sync 1회 실행 → `app/version.json`이 새 버전인지 확인(로컬 config 보존도 함께 확인).
3. 예약작업(장전 sync/개장 루프/마감 후)이 의도한 시각에 등록됐는지 `schtasks /Query`로 확인.
