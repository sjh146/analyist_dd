#!/usr/bin/env bash
# trader-agent 저널 유지보수 (평일 16:30, 장 마감·루프 종료 후)
#  · decisions: 진단 로그(머니 기록 아님) — 14일 초과분만 삭제
#  · freelist 비율이 20% 넘으면 VACUUM
#  · trades 는 절대 건드리지 않는다
set -uo pipefail
PY=/mnt/c/Users/jhshi/Python312-64/python.exe
cd /mnt/c/Users/jhshi/trader-agent || exit 1

# 루프가 돌고 있으면 손대지 않는다(잠금·손상 방지)
# 주의: powershell 자기 자신의 -Command 문자열에도 'run_market_loop' 이 들어가므로
# 반드시 Name='python.exe' 로 한정한다(2026-11-30 오탐 실측).
if powershell.exe -NoProfile -Command "if (Get-CimInstance Win32_Process -Filter \"Name='python.exe'\" | Where-Object { \$_.CommandLine -match 'run_market_loop' }) { exit 0 } else { exit 1 }" >/dev/null 2>&1; then
  echo "SKIP: 루프 실행 중 — 저널 유지보수 생략"
  exit 0
fi

"$PY" -X utf8 - <<'PYEOF'
import os, sqlite3, sys
sys.stdout.reconfigure(encoding="utf-8")
p = r"C:\Users\jhshi\trader-agent\journal\trade_journal.sqlite3"
if not os.path.exists(p):
    sys.exit(0)
c = sqlite3.connect(p)
before = os.path.getsize(p)
old = c.execute("select count(*) from decisions where ts < datetime('now','-14 days','localtime')").fetchone()[0]
if old:
    c.execute("delete from decisions where ts < datetime('now','-14 days','localtime')")
    c.commit()
pages = c.execute("pragma page_count").fetchone()[0]
free = c.execute("pragma freelist_count").fetchone()[0]
ratio = (free / pages) if pages else 0
vacuumed = False
if ratio > 0.20:
    c.execute("VACUUM")
    vacuumed = True
c.close()
after = os.path.getsize(p)
if old or vacuumed:
    print(f"저널 정리: decisions {old}건 삭제 · freelist {ratio:.0%} · VACUUM {'실행' if vacuumed else '생략'} · {before/1048576:.1f}MB → {after/1048576:.1f}MB")
PYEOF
