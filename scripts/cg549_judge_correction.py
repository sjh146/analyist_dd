#!/usr/bin/env python3
"""CG548·CG549 판정 정정 기록 — 사전등록 셀(gate.bands.on)로 다시 판정해 원장에 append.

왜: 두 항목은 success 에 "판정 셀 = gate.bands.on" 을 명시했는데 metric 이 fillable_topk_expectancy
라서 전표본 셀(게이트 무시)로 판정됐다. 새 판정기 gate_arm_topk 가 등록 셀을 읽는다.
원장은 append-only 이므로 기존 행은 건드리지 않고 정정 행을 덧붙인다(선례 CG522).

사용: python3 scripts/cg549_judge_correction.py   (이미 기록했으면 다시 실행하지 말 것)
"""
import json
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, "/home/jhshi/analyist_dd/scripts")
import model_engineer_cycle as m

LEDGER = "/home/jhshi/analyist_dd/data/reports/model_engineer_ledger.jsonl"
OVN = "/home/jhshi/analyist_dd/services/xgboost-ml/reports/overnight"

JOBS = [
    ("CG548", [("cg548_k4_gate5.json", 4, "0.3%p")], "on"),
    ("CG549", [("cg549_150u_k4_gate5_fee0.0005.json", 4, "0.3%p"),
               ("cg549_150u_k4_gate5_fee0.001.json", 4, "0.4%p")], "on"),
]


def load_orig():
    out = {}
    with open(LEDGER, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except json.JSONDecodeError as e:
                print(f"경고: 원장 행 파싱 실패 — {e}", file=sys.stderr)
                continue
            if r.get("id") in ("CG548", "CG549") and not (r.get("parsed") or {}).get("correction"):
                out[r["id"]] = r
    return out


def main():
    orig = load_orig()
    out = []
    for item_id, cells, band in JOBS:
        base = orig.get(item_id)
        if not base:
            print(f"SKIP {item_id}: 원본 원장 기록 없음")
            continue
        parts, verdicts, first = [], [], None
        for fn, k, fee in cells:
            p = os.path.join(OVN, fn)
            if not os.path.exists(p):
                parts.append(f"{fn}: 파일 없음")
                continue
            parsed = m.parse_fillable_topk_expectancy(p, 0.0)
            item = {"id": item_id, "metric": "gate_arm_topk", "gate_band": band,
                    "money_k": [k], "money_min_net": 0.1, "money_min_t": 2.0,
                    "money_min_sessions": 40}
            v, det, d0 = m.judge_gate_arm_topk(item, parsed)
            verdicts.append(v)
            if first is None:
                first = d0
            parts.append(f"{fee}: {v} — {det}")
        verdict = "신호있음" if verdicts and all(v == "신호있음" for v in verdicts) else "노이즈"
        detail = ("정정(사후 판정·등록 셀 기준) — 구 판정 '"
                  + str(base.get("verdict")) + "' 은 게이트를 무시한 **전표본 셀**을 읽은 값이다. "
                  + " | ".join(parts))
        out.append({
            "ts": None, "id": item_id,
            "title": str(base.get("title")) + " [판정 정정: 등록 셀 gate.bands.on]",
            "rc": 0, "elapsed_min": 0.0, "log": base.get("log"),
            "metric": "gate_arm_topk",
            "parsed": {"correction": True, "prior_verdict": base.get("verdict")},
            "verdict": verdict, "detail": detail, "reported": True,
            "validation": base.get("validation"), "reported_at": None,
        })
        print(f"{item_id}: 구={base.get('verdict')} → 신={verdict}")
        print("   " + detail[:500])
    if not out:
        print("append 없음")
        return
    now = datetime.now(timezone(timedelta(hours=9)))
    with open(LEDGER, "a", encoding="utf-8") as f:
        for r in out:
            r["ts"] = now.isoformat()
            r["reported_at"] = now.isoformat()
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
    print(f"\n원장 append {len(out)}행")


if __name__ == "__main__":
    main()
