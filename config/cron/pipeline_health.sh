#!/usr/bin/env bash
# 파이프라인 건강 점검 — 문제가 있을 때만 Discord 로 알린다.
set -uo pipefail
cd /home/jhshi/analyist_dd || exit 0
LOG=/home/jhshi/analyist_dd/reports/cron_pipeline_health.log
OUT=$(/usr/bin/python3 scripts/pipeline_health.py 2>&1 | tail -18)
printf '%s\n%s\n\n' "=== $(date '+%F %T') ===" "$OUT" >> "$LOG"
case "$OUT" in
  *"문제 0건"*) exit 0 ;;
esac
printf '[파이프라인 점검 %s]\n%s\n' "$(date +%m-%d)" "$OUT" \
  | /home/jhshi/.local/bin/hermes send -t 'discord:#bc250' >> "$LOG" 2>&1
exit 0
