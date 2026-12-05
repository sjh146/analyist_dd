#!/usr/bin/env bash
# KIS 우선 분봉 수집 — 거래량이 있는 유일한 소스. 실패·누락분만 네이버가 채운다.
# 실행: 평일 16:05 (장 마감 후). 네이버 백필은 16:25 로 밀려 뒤에서 빈 칸만 채운다.
set -uo pipefail

REPO=/home/jhshi/analyist_dd
COLLECTOR=$REPO/services/kis-collector
DATE="${1:-$(date +%Y%m%d)}"
LOG=$REPO/reports/cron_minute_kis.log

set -a
. "$REPO/.env"
set +a
export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT="${POSTGRES_HOST_PORT:-5434}"
export KIS_REQUEST_DELAY="${KIS_MINUTE_DELAY:-0.15}"

cd "$COLLECTOR" || exit 1
echo "=== $(date '+%F %T') KIS 분봉 시작 ($DATE) ===" >> "$LOG"
/usr/bin/python3 -m kis_app.main --job minute --date "$DATE" \
    --universe-file "$REPO/data/minute_universe.json" \
    --deadline 19:30 >> "$LOG" 2>&1
rc=$?
echo "=== $(date '+%F %T') KIS 분봉 종료 rc=$rc ===" >> "$LOG"
exit 0
