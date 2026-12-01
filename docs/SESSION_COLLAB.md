# 세션 협업 규약 (터미널 · 디스코드 게이트웨이 · 크론)

같은 머신에서 **두 Hermes 세션 + 다수 크론**이 같은 저장소를 쓴다. 2026-11-26 에 게이트웨이가
`trader-agent/config_live.json` 의 edge 값을 4→5 로 덮어쓰는 사고가 있었다. 이 문서는 그 재발 방지 규약이다.

## 1. 영역 등급 (파일 단위 소유권)

### A. 터미널 전속 — 게이트웨이는 **읽기만**
```
C:\Users\jhshi\trader-agent\**             (config_live.json, trader_core/**, runner/**, bridge/**, journal/**)
```
- 쓰기·커밋·설정변경 **금지**. 변경이 필요하면 `docs/ASK_TERMINAL_SESSION.md` 에 요청만 남긴다.
- 장중(09:00–15:30)에는 읽기도 최소화(저널은 WAL 사본으로 읽는다 — `real_account_watch.py` 패턴).

### B. 게이트웨이 전속 — 잠금 없이 커밋 가능
```
analyist_dd/scripts/audit_terminal_session.py      analyist_dd/scripts/net_expectancy.py
analyist_dd/scripts/handoff_contract_check.py      analyist_dd/scripts/run_test_suites.py
analyist_dd/scripts/lint_agent_rules.py            analyist_dd/scripts/strip_comments.py
analyist_dd/scripts/real_account_watch.py          analyist_dd/scripts/session_lock.py
analyist_dd/docs/ASK_TERMINAL_SESSION.md           analyist_dd/docs/DISCORD_BRIDGE.md
analyist_dd/docs/CODE_POLICY.md                    analyist_dd/docs/SESSION_COLLAB.md
게이트웨이가 만든 Hermes 크론 (lint/test/handoff/terminal-audit/real-account-watch 등)
```

### C. 공유 위험 — **잠금 필수**
최근 7일 실제 수정 횟수(충돌 확률 순):
```
docs/QUANT_MODEL_BACKLOG.json   120회      docs/QUANT_BOARD.md              44회
scripts/model_engineer_cycle.py  40회      docs/QUANT_TRADER_BACKLOG.json   15회
docs/QUANT_RESEARCH_BACKLOG.json 13회      docs/QUANT_FINDINGS.md / SCOREBOARD.md
services/xgboost-ml/app/models/champion/**  (모델 파일 교체)
scripts/daytrading_screener.py / scripts/day_trading_engine/scoring.py  (스크리너)
```

## 2. 쓰기 절차

### B 영역
```bash
vim scripts/xxx.py
/usr/bin/python3 -m py_compile scripts/xxx.py
git add <files> && git commit -m "..." && git push
```

### C 영역 — 반드시 잠금 안에서, 원자적으로
```bash
python3 scripts/session_lock.py run quant_board --owner discord --ttl 300 -- \
  /usr/bin/python3 scripts/_apply_backlog_change.py
# 스크립트 안에서: load → modify → tmp write → os.replace → git add/commit
# 실패하면 아무것도 바꾸지 않는다(중간 상태 금지)
```

### A 영역 (터미널 파일)
```bash
# 하지 않는다. 필요하면:
#   1) docs/ASK_TERMINAL_SESSION.md 에 요청 추가 + 커밋
#   2) 사용자가 터미널 세션에 "ASK 문서 확인해줘" 한 줄
```

## 3. 충돌 시 규칙
- 커밋 전 `git pull --rebase` (원격이 앞서 있으면)
- 충돌 시 **최신 파일 기준으로 내 변경만 재적용** (상대 변경을 되돌리지 않는다)
- 이미 커밋된 상대 변경을 되돌려야 하면 **커밋하지 말고 사용자에게 보고**
- 한 커밋 = 한 주제. 잠금은 짧게(TTL 300초), 끝나면 즉시 해제

## 4. 장중 규칙 (09:00–15:30 KST)
```
· A 영역 쓰기 금지 (예외: 사용자 명시 지시 + 장 마감 후 적용 예약)
· C 영역 중 스크리너/피드 관련은 쓰지 않음 (장중 후보 발행에 영향)
· B 영역과 docs 만 작업
```

## 5. 사고 이력
| 날짜 | 사고 | 교훈 |
|---|---|---|
| 2026-11-26 | 게이트웨이가 config_live.json edge 4→5 덮어씀 | A 영역 규칙 제정 |
| 2026-11-28 | 미체결 취소가 일일한도·쿨다운·자본 3중 소모 | 터미널 자체 발견·수정 |
| 2026-12-01 | 게이트웨이가 고변동성을 문제로 오판 → ATR 손절 제안 철회 | 실측(net) 없이 규칙 제안 금지 |

## 7. 요청 전달 자동화 — pre_llm_call 훅 (2026-12-01)

메일박스(11-30 제거)가 실패한 이유는 "수신자가 폴링하지 않음"이었다. 훅은 **수신자 턴에 붙는다**.

```
디스코드 세션:  /usr/bin/python3 scripts/ask_inbox.py add --summary "요청" --ref "경로"
터미널 세션:    턴 시작 시 아래 컨텍스트가 user 메시지에 자동 주입됨
                "[게이트웨이 요청 대기 N건] ... ASK001 ..."
                답을 적고 → /usr/bin/python3 scripts/ask_inbox.py answer ASK001 --note "요약"
```

| 항목 | 값 |
|---|---|
| 인박스 | `data/state/ask_inbox.json` |
| 훅 스크립트 | `~/.hermes/agent-hooks/inject_ask_inbox.sh` |
| config | `hooks.pre_llm_call` + `hooks_auto_accept: true` |
| 허용목록 | `~/.hermes/shell-hooks-allowlist.json` |
| 적용 시점 | **세션 재시작 후** (훅은 시작 시 로드) |
| 동작 로그 | `data/state/hook_platform.log` |

주의 두 가지:
1. `cli` 플랫폼에서만 주입한다(discord 세션은 `{}` 반환). 판정 근거는 payload 의 `extra.platform`.
2. 훅 스크립트를 수정하면 `script_mtime_at_approval` 이 어긋나 **실행이 건너뛰어진다**.
   수정 후 `hermes hooks doctor` 로 확인하고, 필요하면 허용목록의 mtime 을 갱신한다.

검증(2026-12-01 완료): `hermes hooks doctor` → exists/executable · allowlisted · unchanged · valid JSON.
수동 페이로드 시험 → `cli` 는 context JSON, `discord` 는 `{}`, rc=0.

## 8. 기계 강제 — 커밋 가드 · 크론 단독 소유 (2026-12-01)

규약이 문서로만 있으면 지켜지지 않는다(11-26 사고). 아래 3가지로 **기계가 막는다**.

### 8.1 영역 판정 + 커밋 훅
```bash
python3 scripts/area_guard.py areas                 # 경로 → 영역(A/B/C/D) 표
python3 scripts/area_guard.py check --owner gateway # 스테이징 파일 검사
```
| 영역 | 소유자 | 예 |
|---|---|---|
| A | **terminal 전속** | cron/, deploy/, feed_export.py, code_publish_auto.py, api_health_probe.py |
| B | **gateway 전속** | docs/QUANT_*BACKLOG.json, QUANT_BOARD.md, model_engineer_cycle.py |
| C | 공유(잠금 필요) | scripts/(그 외), docs/(그 외), services/ |
| D | 자유 | data/ 산출물·로그·캐시 |

훅 설치(각 세션이 한 번):
```bash
install -m 755 tools/git_hooks/pre-commit .git/hooks/pre-commit
export SESSION_OWNER=gateway     # 게이트웨이 세션에서
```
- A 위반은 **항상 차단**(rc=2). B 위반도 차단. C는 잠금 없으면 경고.
- 사용자가 명시적으로 예외를 지시한 경우에만 `SESSION_OWNER` 를 바꿔 커밋하고, 커밋 메시지에 사유를 남긴다.

### 8.2 crontab 은 터미널 단독 소유
`crontab -l > tmp` → 수정 → `crontab tmp` 는 **병합이 없다**. 두 세션이 각자 하면 나중 쪽이 상대 변경을 통째로 날린다.
```
게이트웨이:  python3 scripts/cron_request.py add --schedule "30 7 * * 1-5" \
                --command "/home/jhshi/cron/foo.sh" --why "이유"
터미널:      python3 scripts/cron_request.py list   → 반영 후 done CRQxxxxxx --note "..."
```
큐: `data/state/cron_requests.json`

### 8.3 분업표 (현재)
| 작업 | 담당 | 근거 |
|---|---|---|
| 라이브 트레이더 코드·설정·주문 경로 | terminal | TRADER_LIVE_OWNERSHIP.md |
| 크론 추가/시각 변경/가드 | terminal | 8.2 |
| 피드 생성·게시·코드 번들 | terminal | deploy 사슬 |
| API·수집기 생존 점검 | terminal | api_health_probe.py |
| 백로그 등록·판정(CG·R 번호) | gateway | QUANT_*BACKLOG.json |
| 엔지니어·연구 루프(모델·피처 A/B) | gateway | model_engineer_cycle.py |
| 보드·스코어보드·리포트 문서 | gateway | QUANT_BOARD.md, SCOREBOARD.md |
| 장중 관측·검증 요약 | terminal(실행) + gateway(기록) | intraday_verify.sh → 보드 |

### 8.4 충돌이 났을 때
1. 커밋 전 `git fetch && git rebase origin/master`
2. 상대 커밋을 되돌리지 말고 **내 변경만 재적용**
3. A 영역 파일이 상대에 의해 바뀌었으면 **즉시 사용자에게 보고**(자동 원복 금지)

### 8.5 예외 — 전역 정책 스윕(린트·주석 제거 등)
A 영역 파일까지 손대야 하는 전역 작업(예: 12-01 `233feda` 코드정책 주석 102건 제거)은 아래로만 허용한다.
```bash
AREA_GUARD_FORCE=1 git commit ...   # 위반은 경고로 낮아진다
```
조건 3개(모두 지킬 것):
1. 커밋 메시지 첫 줄에 `[전역정책]` 표기 + 사유
2. **동작 변경 금지** — 포맷·주석·예외 처리만. 로직을 바꾸면 A 소유자(터미널)에게 요청
3. 커밋 후 `python3 -m pytest tests/ -q` 로 회귀 확인

## 9. 요청 → 자동 실행 트리거 (2026-12-01)

### 9.1 훅(소프트) 과 워커(하드) 의 차이
| 경로 | 동작 | 한계 |
|---|---|---|
| `pre_llm_call` 훅 | 터미널 세션이 **턴을 시작할 때** user 메시지에 대기 요청을 주입 | 요청이 와도 턴이 없으면 아무 일도 안 일어남 |
| `ask_worker.sh` 크론 | 15분마다 인박스를 폴링 → 대기 항목이 있으면 `hermes -z` 1회 실행으로 **실제 처리** | 유휴 시 비용 0(대기 0건이면 즉시 종료) |

```bash
python3 scripts/ask_inbox.py pending-count   # 0 이면 워커는 즉시 종료
python3 scripts/ask_inbox.py claim --limit 3 # 대기 → working(중복 처리 방지, 60분 TTL)
ASK_WORKER_DRY=1 scripts/ask_worker.sh       # 프롬프트만 출력(실행 안 함)
```

### 9.2 워커가 지키는 규칙(프롬프트에 강제 주입)
```
1) 요청 내용을 인박스에서 확인 → 구현 또는 실측 기각(추측 금지)
2) 테스트 실행(analyist_dd: pytest tests/ -q / trader-agent: trader_core·runner)
3) 통과 시 커밋·푸시(커밋 메시지에 ASKxxxx)
4) ask_inbox.py answer <ID> --note "무엇을/왜" 로 회신
5) 디스코드 3줄 보고
금지: config_live.json 리스크 파라미터 변경 / 장중 trader-agent 코드 수정 /
      테스트 실패 상태 커밋 / 승인 필요 항목의 임의 구현(제안만)
```
- 실행 시간창: 평일 07:00~22:45, **08:10~09:30·14:45~15:40 은 건너뜀**(매매 경로 자원 경합 방지)
- 건너뛸 때는 claim 을 `reopen` 으로 되돌려 다음 회차가 집어간다
- 로그: `reports/ask_worker.log`
