#!/usr/bin/env python3
"""_me_tick_20261201_1810.py — 2026-12-01 18:1x 장외 틱 백로그 정정 (CG469 종결·CG463 구현 기록).

실측 근거(2026-12-01 18:1x, psql + 패널 npz 교차):
  · minute_bars 전구간(391봉) 패널 커버: 11-20 27/200 → **11-24 27/200 → 11-26 200/200** → 11-27 200/200 → 11-30 200/200
  · 수집 유니버스(data/minute_universe.json) 473종목, 패널 200종목 교집합 **200** (누락 0)
  → CG469 의 차단 사유("패널 교집합 27/200")는 11-26 유니버스 교체로 이미 해소됐다.
    남은 조건은 '전구간일 20일 축적'뿐이고 그 시계는 11-26 부터다(20거래일 ≈ 2026-12-24).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(PROJ, "docs/QUANT_MODEL_BACKLOG.json")
KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST).replace(microsecond=0).isoformat()

d = json.load(open(PATH, encoding="utf-8"))
items = d["items"]
by_id = {i["id"]: i for i in items}

cg469 = by_id["CG469"]
cg469["status"] = "done"
cg469["result"] = {
    "verdict": "해소 — 수집 유니버스가 이미 패널 200종목을 전부 덮는다(승인 불필요)",
    "detail": ("실측 2026-12-01 18:1x: minute_bars 전구간(391봉) 패널 커버 11-20 27/200 → "
               "11-24 27/200 → 11-26 200/200 → 11-27 200/200 → 11-30 200/200. "
               "data/minute_universe.json = 473종목(11-26 18:48 갱신), 패널 200종목 교집합 200(누락 0). "
               "minute_bars 1일 종목수 11-26 473 · 11-27 473 · 11-30 356(패널 200종목은 전부 포함)."),
    "evidence": {
        "panel_codes": 200, "universe_codes": 473, "overlap": 200,
        "full_bar_panel_cover": {"2026-11-20": 27, "2026-11-24": 27, "2026-11-25": 27,
                                 "2026-11-26": 200, "2026-11-27": 200, "2026-11-30": 200},
    },
}
cg469["note"] = ((cg469.get("note") or "").rstrip()
                 + f" | {NOW} 엔지니어 실측 종결: 스테이징 파일 교체(data/minute_universe_panel300.json)는 "
                   "불필요 — 운영 유니버스가 이미 473종목으로 바뀌어 패널 200/200 을 덮는다. "
                   "남은 차단은 코드 집합이 아니라 '전구간일 20일 축적'이며 시계는 11-26 부터(≈2026-12-24).")
cg469["updated_at"] = NOW

cg463 = by_id["CG463"]
cg463["status"] = "needs_setup"
cg463["note"] = ((cg463.get("note") or "").rstrip()
                 + f" | {NOW} 엔지니어 구현(자율): scripts/model_engineer_cycle.py 의 "
                   "parse_baseline_protocol_gap 이 pairs[arm] 에 se·t 를 만들고, "
                   "judge_baseline_protocol_gap 이 detail 에 '짝 t ±' 와 '|t|<2 레벨 잡음 구간' 을 병기한다. "
                   "**판정 문턱·verdict 는 불변**(회귀 11/11·21/21·14/14 PASS, 신규 _cg463_pair_t_test.py 7/7 PASS). "
                   "남은 승인 대상은 하나뿐: Δ≥+0.02 인데 |짝 t|<2 인 런을 '노이즈'로 강등할지(1줄 조건 추가).")
cg463["updated_at"] = NOW

d["updated_at"] = NOW
d["updated"] = NOW
tmp = PATH + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False, indent=2)
    f.write("\n")
os.replace(tmp, PATH)
print("updated", PATH, "items", len(items))
print("CG469", cg469["status"], "| CG463", cg463["status"])
