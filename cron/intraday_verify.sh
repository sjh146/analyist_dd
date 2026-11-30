#!/usr/bin/env bash
# 장중 검증 요약 (평일 11:05 · 14:35 → Discord)
# 새 규칙(시장확률 사이징·갭 지연·지정가 청산)이 실제로 적용되는지 눈으로 확인하기 위한 보고.
set -uo pipefail
PY=/mnt/c/Users/jhshi/Python312-64/python.exe
"$PY" -X utf8 - <<'PYEOF'
import json, os, sqlite3, sys
from datetime import date
sys.stdout.reconfigure(encoding="utf-8")

STATE = r"C:\Users\jhshi\trader-agent"
DB = os.path.join(STATE, "journal", "trade_journal.sqlite3")
MP = "/home/jhshi/analyist_dd/data/state/market_probability.json"
today = date.today().isoformat()

p_up = gap = cap = None
try:
    d = json.load(open(MP, encoding="utf-8"))
    k = (d.get("index") or {}).get("KOSDAQ") or {}
    p_up, gap = k.get("p_up"), k.get("gap_est_pct")
    if p_up is not None:
        p = float(p_up)
        cap = 2 if p <= 0.45 else 6 if p >= 0.65 else int(min(6, 2 + round((p - 0.45) / 0.05)))
except Exception:
    pass

rows = []
if os.path.exists(DB):
    c = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    c.row_factory = sqlite3.Row
    rows = [dict(r) for r in c.execute(
        "select code,price,qty,exit_price,pnl,pnl as p,exit_reason,algo_json from trades where date(ts)=?", (today,))]
    c.close()

entered = [r for r in rows if "cancelled unfilled" not in str(r.get("exit_reason") or "")]
closed = [r for r in entered if r.get("exit_price")]
limit_exits = 0
for r in closed:
    try:
        if json.loads(r.get("algo_json") or "{}").get("exit_order") == "limit":
            limit_exits += 1
    except Exception:
        pass
with_mult = 0
for r in entered:
    try:
        if json.loads(r.get("algo_json") or "{}").get("market_mult") is not None:
            with_mult += 1
    except Exception:
        pass

pnl = sum(float(r.get("pnl") or 0) for r in closed)
parts = [f"[장중검증 {today}] 진입 {len(entered)}건" + (f"/한도 {cap}건" if cap else "")]
if p_up is not None:
    parts.append(f"시장확률 {float(p_up)*100:.1f}% · 갭예상 {gap:+.2f}%" if gap is not None else f"시장확률 {float(p_up)*100:.1f}%")
if entered:
    parts.append(f"배율기록 {with_mult}/{len(entered)}")
if closed:
    parts.append(f"청산 {len(closed)}건(지정가 {limit_exits}) · 실현 {pnl:+.0f}원")
if not entered:
    parts.append("아직 진입 없음")
print(" · ".join(parts))
PYEOF
