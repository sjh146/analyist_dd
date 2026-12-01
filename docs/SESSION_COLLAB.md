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
