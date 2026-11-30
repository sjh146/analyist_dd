# 터미널 세션 ↔ 디스코드 게이트웨이 세션 연결

두 세션은 같은 머신에서 돌지만 **대화를 공유하지 않는다**(세션 격리).

> **2026-11-30 변경**: 메일박스(`~/.hermes/mailbox/`, `scripts/mailbox.py`, `mailbox-flush` 크론)는
> **사용자 지시로 제거**했다. 턴 기반 에이전트는 스스로 폴링하지 않아 메시지가 읽히지 않았고,
> 우편함이 아니라 알림이 필요했다. 남은 경로는 아래 3가지다.

## 1. 터미널 → 디스코드 (즉시)

```bash
hermes send -t discord:#bc250 "보고 내용"
```

- `hermes send` 는 **LLM을 거치지 않는다**. 게이트웨이 자격증명만 재사용하므로 즉시·저렴하다.
- 홈 채널이 설정돼 있지 않아 `-t discord:#bc250` 처럼 채널을 명시해야 한다(2026-11-29 실측).

## 2. 디스코드 → 터미널 (공유 파일 + 사용자 전달)

디스코드 세션이 저장소에 요청 문서를 남기고, **사용자가 터미널 세션에 한 줄로 알려주는** 방식.
(파일에 쓰기만 해서는 터미널이 읽지 않는다 — 2026-11-30 실측: 4건 미확인)

```bash
# 디스코드 세션 쪽: 요청 문서 작성
analyist_dd/docs/ASK_TERMINAL_SESSION.md          # 상세 근거 + 회신 절
C:\Users\jhshi\trader-agent\ASK_GATEWAY_SESSION.md  # repo 루트(untracked) → git status 에 노출

# 사용자: 터미널 세션에 "docs/ASK_TERMINAL_SESSION.md 확인해줘" 한 줄
# 터미널 쪽: 해당 파일의 "회신" 절에 답을 적는다 → 다음 확인 때 게이트웨이가 읽는다
```

## 3. 과거 대화 열람 (읽기 전용)

```bash
hermes sessions list --source discord      # 최근 디스코드 세션
hermes sessions export <id> --format md    # 대화 내용 추출
```

터미널 세션은 `session_search(query=...)` 로도 과거 디스코드 지시를 찾을 수 있다.

## 소유권 경계 (중요)

| 영역 | 소유 세션 |
|------|-----------|
| 라이브 트레이더 (`C:\Users\jhshi\trader-agent`: config_live·trader_core·루프) | 터미널 |
| analyist_dd 백로그·크론·리포트·피드 | 디스코드 게이트웨이 |
| 규칙 레지스트리·검증 원장 | 터미널(쓰기), 디스코드(읽기) |

디스코드 세션은 트레이더 파일을 **읽기 전용**으로 보고, 변경이 필요하면 2번 경로로 요청한다.
(2026-11-26 사고: 게이트웨이가 edge 4→5 를 덮어씀)

## 크론

- `model-signal-validation` — 평일 18:10 규칙 검증 원장 기록
