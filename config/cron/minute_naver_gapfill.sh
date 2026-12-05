#!/usr/bin/env bash
# 네이버 분봉 보완 — KIS 가 못 채운 칸만 남는다(ON CONFLICT DO NOTHING 이라 덮어쓰지 않음).
# 네이버 분봉은 거래량을 주지 않으므로 **가격 보완용**이다.
set -uo pipefail

REPO=/home/jhshi/analyist_dd
LOG=$REPO/reports/cron_minute_backfill.log
DATE=$(date +%F)
CODES=$REPO/reports/minute_codes_${DATE}.txt

set -a
. "$REPO/.env"
set +a
export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT="${POSTGRES_HOST_PORT:-5434}"

cd "$REPO" || exit 1
echo "=== $(date '+%F %T') 네이버 보완 시작 ($DATE) ===" >> "$LOG"
/usr/bin/python3 scripts/minute_cover_codes.py --date "$DATE" >> "$LOG" 2>&1

if [ -f "$CODES" ]; then
  /usr/bin/python3 scripts/naver_minute_backfill.py \
      --from "$(date -d '-6 days' +%F)" --to "$DATE" \
      --codes-file "$CODES" --sleep 0.3 >> "$LOG" 2>&1
fi
echo "=== $(date '+%F %T') 네이버 보완 종료 ===" >> "$LOG"
exit 0
