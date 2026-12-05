#!/usr/bin/env bash
# 실시간 돌파 신호 러너 — 장중 틱 수신 즉시 판정(주문 없음).
# 08:50 기동, 15:35 종료. 신호는 breakout_signals_rt.jsonl 에 쌓이고
# scripts/score_breakout_signals.py 로 채점한다.
set -uo pipefail

REPO=/home/jhshi/trader-agent
LOG=$REPO/logs/rt_signal.log
mkdir -p "$REPO/logs"
cd "$REPO" || exit 1

echo "=== $(date '+%F %T') 실시간 신호 러너 시작 ===" >> "$LOG"
/usr/bin/python3 -m kis_ws.signal_runner \
  --codes-file /home/jhshi/analyist_dd/data/state/rt_universe.txt \
  --limit 40 --minutes 400 >> "$LOG" 2>&1
echo "=== $(date '+%F %T') 종료 ===" >> "$LOG"
tail -3 "$LOG"
