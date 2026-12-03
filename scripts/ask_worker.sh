#!/usr/bin/env bash
# 게이트웨이 요청 자동 실행 워커 — 디스코드가 요청을 남기면 터미널 권한으로 집어서 처리한다.
#
# WHY(2026-12-01 사용자 요청): pre_llm_call 훅은 "사용자 메시지가 있을 때"만 컨텍스트를
# 주입한다. 즉 요청이 와도 내가 턴을 시작하지 않으면 아무 일도 일어나지 않았다.
# 이 워커는 10분마다 인박스를 확인해, 대기 항목이 있으면 hermes 1회 실행으로 처리한다.
#
# 안전 규칙(프롬프트에 함께 주입):
#   · A영역(라이브 트레이더·크론·배포)만 수정. config_live.json 리스크 파라미터 변경 금지
#   · 장중(09:00~15:30)에는 trader-agent 코드 수정 금지(재기동 필요 → 매매 중단 위험)
#   · 항상 pytest 를 돌리고, 실패하면 커밋하지 않는다
#   · 처리 결과는 ask_inbox answer + 디스코드 보고로 남긴다
set -uo pipefail
exec 9>/tmp/ask_worker.lock
flock -n 9 || exit 0

PROJ=/home/jhshi/analyist_dd
cd "$PROJ" || exit 0

N=$(/usr/bin/python3 scripts/ask_inbox.py pending-count 2>/dev/null | tail -1)
case "${N:-0}" in ''|*[!0-9]*) exit 0 ;; esac
[ "$N" -eq 0 ] && exit 0

CLAIMED=$(/usr/bin/python3 scripts/ask_inbox.py claim --limit 3 --owner worker 2>/dev/null | tail -1)
[ -z "${CLAIMED:-}" ] && exit 0

HHMM=$(date +%H%M)
# 개장 준비(08:10~09:30)와 청산 창(14:45~15:40)에는 돌지 않는다 — 매매 경로와 자원 경합 방지.
if { [ "$HHMM" -ge 810 ] && [ "$HHMM" -le 930 ]; } || { [ "$HHMM" -ge 1445 ] && [ "$HHMM" -le 1540 ]; }; then
  /usr/bin/python3 scripts/ask_inbox.py reopen "$CLAIMED" >/dev/null 2>&1 || true
  exit 0
fi
if [ "$HHMM" -ge 900 ] && [ "$HHMM" -le 1530 ]; then WINDOW="장중(trader-agent 코드 수정 금지)"; else WINDOW="장외"; fi

PROMPT=$(cat <<EOF
[자동 요청 워커] 게이트웨이(디스코드)가 남긴 요청 ${CLAIMED} 를 처리하라. 지금은 ${WINDOW}.

절차:
1) /home/jhshi/analyist_dd/scripts/ask_inbox.py list 로 내용을 확인한다.
2) 각 요청을 실제로 구현하거나, 불가능하면 근거를 측정해 기각한다(추측 금지).
3) 테스트를 실행한다(analyist_dd: pytest tests/ -q, trader-agent: trader_core·runner).
4) 통과하면 커밋·푸시한다. 커밋 메시지에 요청 ID(예: ASK004)를 넣는다.
5) ask_inbox.py answer <ID> --note "무엇을 했는지/왜 기각했는지" 로 회신한다.
6) 마지막에 hermes send -t 'discord:#bc250' 으로 3줄 이내 보고를 보낸다.

비용 시간대(사용자 지시 2026-12-03):
- 측정·백테스트·다중파일 수정 같은 큰 작업은 딥시크 할인 시간대(13~15시, 19시 이후)에만 실행한다.
- 지금이 그 시간대가 아니면 "무거운 측정은 13시/19시 이후로 예약" 이라고 응답에 남기고 가벼운 확인만 한다.

금지:
- config_live.json 의 리스크 파라미터(손절·목표·한도) 변경
- 장중 trader-agent 코드 수정(장 마감 후로 미룬다)
- 테스트 실패 상태로 커밋
- 사용자 승인이 필요한 항목(실주문 경로의 구조 변경)은 구현하지 말고 제안만 남긴다
EOF
)

LOG="$PROJ/reports/ask_worker.log"
{
  echo "=== $(date '+%F %T') 요청 ${CLAIMED} (${WINDOW}) ==="
} >> "$LOG"

if [ "${ASK_WORKER_DRY:-0}" = "1" ]; then
  printf '%s\n' "$PROMPT"
  exit 0
fi

timeout 2700 /home/jhshi/.local/bin/hermes -z "$PROMPT" >> "$LOG" 2>&1
rc=$?
echo "[$(date '+%F %T')] 종료 rc=$rc" >> "$LOG"

if [ "$rc" -ne 0 ]; then
  /home/jhshi/.local/bin/hermes send -t 'discord:#bc250' \
    "[자동 워커] 요청 ${CLAIMED} 처리 실패(rc=$rc). 로그: reports/ask_worker.log" >/dev/null 2>&1 || true
fi
exit 0
