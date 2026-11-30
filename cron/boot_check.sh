#!/usr/bin/env bash
# 부팅 후 자동 점검 (Windows 로그온 → WSL 기동 후 1회)
# cron·브리지·피드가 실제로 살아났는지 확인하고, 문제만 Discord 로 보낸다.
set -uo pipefail
sleep 90
warn=()

pgrep -x cron >/dev/null || warn+=("cron 미실행 (WSL 재기동 필요)")

if ! curl -s -m 8 --noproxy '*' http://127.0.0.1:8100/health 2>/dev/null | grep -q '"connected": *true'; then
  warn+=("브리지 미연결 — 크레온 로그인 필요")
fi

# 피드: 로컬 파일 또는 피드 서버(8090) 중 존재하는 쪽으로 확인
fs=""
for cand in /home/jhshi/trader-agent/data/feed/screener_latest.json \
            /home/jhshi/analyist_dd/data/feed/screener_latest.json; do
  [ -f "$cand" ] && { fs="$cand"; break; }
done
if [ -n "$fs" ]; then
  age_h=$(( ( $(date +%s) - $(stat -c %Y "$fs") ) / 3600 ))
  [ "$age_h" -gt 26 ] && warn+=("피드 오래됨 ${age_h}시간 — 08:20 발행 확인")
elif curl -s -m 8 --noproxy '*' http://127.0.0.1:8090/screener_latest.json 2>/dev/null | grep -q generated_at; then
  :
else
  warn+=("피드 서버·파일 모두 응답 없음 — 피드 서비스 확인")
fi

mp=/home/jhshi/analyist_dd/data/state/market_probability.json
if [ -f "$mp" ]; then
  d=$(( ( $(date +%s) - $(stat -c %Y "$mp") ) / 86400 ))
  [ "$d" -gt 4 ] && warn+=("시장확률 4일 이상 갱신 없음 (07:50 크론)")
fi

if ! powershell.exe -NoProfile -Command "if ((Get-ScheduledTask -TaskName 'trader-loop-sup').State -eq 'Running') { exit 0 } else { exit 1 }" >/dev/null 2>&1; then
  warn+=("루프 감독자(trader-loop-sup) 미실행 — 예약작업 확인")
fi

if [ ${#warn[@]} -gt 0 ]; then
  msg="[부팅 점검 $(date '+%m-%d %H:%M')]"
  for w in "${warn[@]}"; do msg="$msg
  - $w"; done
  printf '%s\n' "$msg"
fi
exit 0
