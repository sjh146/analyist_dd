# 터미널 세션 ↔ 디스코드 게이트웨이 세션 연결

두 세션은 같은 머신에서 돌지만 **대화를 공유하지 않는다**(세션 격리). 연결은 세 가지 경로가 있고,
목적에 따라 다르게 쓴다.

## 1. 터미널 → 디스코드 (즉시)

```bash
hermes send -t discord:#bc250 "보고 내용"
# 또는 큐에 넣고 크론(10분)이 보내게:
python3 scripts/mailbox.py post "보고 내용" --queue
```

- `hermes send` 는 **LLM을 거치지 않는다**. 게이트웨이 자격증명만 재사용하므로 즉시·저렴하다.
- 홈 채널이 설정돼 있지 않아 `-t discord:#bc250` 처럼 채널을 명시해야 한다(2026-11-29 실측).

## 2. 디스코드 → 터미널 (파일)

디스코드 세션이 아래 파일에 JSONL 한 줄을 추가하면 터미널 세션이 읽는다.

```bash
# 디스코드 세션 쪽
echo '{"ts":"2026-11-29T14:00:00","from":"discord","text":"지시 내용"}' \
  >> ~/.hermes/mailbox/to_terminal.jsonl

# 터미널 세션 쪽
python3 scripts/mailbox.py read    # 미확인 메시지 출력
python3 scripts/mailbox.py ack     # 읽음 처리
```

## 3. 과거 대화 열람 (읽기 전용)

```bash
hermes sessions list --source discord      # 최근 디스코드 세션
hermes sessions export <id> --format md    # 대화 내용 추출
```

터미널 세션은 `session_search(query=...)` 로도 과거 디스코드 지시를 찾을 수 있다.
단, **지연**이 있고 실시간 양방향은 아니다 — 그 용도는 1·2번이다.

## 소유권 경계 (중요)

| 영역 | 소유 세션 |
|------|-----------|
| 라이브 트레이더 (`C:\Users\jhshi\trader-agent`: config_live·trader_core·루프) | 터미널 |
| analyist_dd 백로그·크론·리포트·피드 | 디스코드 게이트웨이 |
| 규칙 레지스트리·검증 원장 | 터미널(쓰기), 디스코드(읽기) |

디스코드 세션은 트레이더 파일을 **읽기 전용**으로 보고, 변경이 필요하면 메일박스로 요청한다.
(2026-11-26 사고: 게이트웨이가 edge 4→5 를 덮어씀)

## 크론

- `mailbox-flush` — 10분마다 큐를 디스코드로 전송, 큐가 비면 무음
- `model-signal-validation` — 평일 18:10 규칙 검증 원장 기록
