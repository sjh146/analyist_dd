#!/bin/bash
set -uo pipefail
OUT=/home/jhshi/analyist_dd/reports/live_watch_20261125.log
END=$(date -d "15:40" +%s)
while [ "$(date +%s)" -lt "$END" ]; do
  TS=$(date '+%H:%M:%S')
  BR=$(curl -s -m 6 --noproxy '*' -o /dev/null -w '%{http_code}' http://127.0.0.1:8100/health 2>/dev/null)
  FEED=$(curl -s -m 6 --noproxy '*' -o /dev/null -w '%{http_code}' http://127.0.0.1:8090/screener_latest.json 2>/dev/null)
  POS=$(curl -s -m 8 --noproxy '*' http://127.0.0.1:8100/positions 2>/dev/null | python3 -c "
import sys,json
try:
    d=json.load(sys.stdin)
except Exception:
    print('positions?'); raise SystemExit
p=d.get('positions',[])
print(' '.join(f\"{x['code']}:{x['qty']}@{x['eval_pnl']:+.2f}%\" for x in p) or 'flat')" 2>/dev/null)
  BAL=$(curl -s -m 8 --noproxy '*' http://127.0.0.1:8100/balance 2>/dev/null | python3 -c "
import sys,json
try:
    d=json.load(sys.stdin)['balance']; print(f\"eq={d['equity']} cash={d['cash']}\")
except Exception: print('balance?')" 2>/dev/null)
  EXITS=$(grep -E 'exit |tick stop|take profit|monitor (stop|max_hold)' /mnt/c/Users/jhshi/trader-agent/runner.log | tail -2 | tr -d '\r' | cut -c1-90 | tr '\n' ';')
  echo "$TS bridge=$BR feed=$FEED $BAL pos[$POS] last[$EXITS]" >> "$OUT"
  sleep 300
done
echo "watch done $(date '+%H:%M:%S')" >> "$OUT"
