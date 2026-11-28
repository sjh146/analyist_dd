#!/usr/bin/env python3
"""회귀: summary_out 이 셸 루프 템플릿(...$F.json)이면 다중 산출 집계가 실제로 돈다.

WHY(실측 2026-11-29 07:0x, CG565): summary_out 이 `reports/overnight/cg565_recent_k2_fee$F.json`
로 적혀 있어 `_multi_out_aggregate` 의 `if item['summary_out']: return None` 가드가 집계를
건너뛰었고, 판정은 마지막 파일(fee 0.001) 하나로 내려갔다(경고만 붙음). 조건별 부호가 갈리는
실험에서는 그 하나가 거짓말이 된다.

검증 3건(전부 PASS 여야 한다):
  T1 템플릿 summary_out + 형제 파일 2개 → 노이즈 + 두 파일 라벨이 detail 에 모두 있다
  T2 고정 summary_out(단일 파일 계약)   → None(집계 미적용, 현행 동작 유지)
  T3 루프 없는 커맨드                    → None
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import model_engineer_cycle as mec  # noqa: E402

PROJ = mec.PROJ
ITEM = {
    "id": "CG565",
    "metric": "fillable_topk_expectancy",
    "summary_out": "reports/overnight/cg565_recent_k2_fee$F.json",
    "command": (
        "docker exec stock_xgboost_ml sh -c 'cd /app && export PYTHONPATH=/app && "
        "for F in 0.0005 0.001; do timeout 900 python -u scripts/fillable_topk_expectancy.py "
        "--arm-jsonl /app/reports/overnight/cg534_po.jsonl --arm-tag LBL_overnight_h1 "
        "--k 2 --json-out /app/reports/overnight/cg565_recent_k2_fee$F.json; done'"
    ),
}

ok = True


def check(name, cond, info=""):
    global ok
    print(f"{'PASS' if cond else 'FAIL'} {name} {info}")
    ok = ok and cond


glob = mec._loop_out_glob(ITEM)
files = mec._multi_out_files(ITEM, 0)
check("T1a glob", bool(glob) and glob.endswith("cg565_recent_k2_fee*.json"), f"glob={glob}")
check("T1b files>=2", len(files) >= 2, f"n={len(files)}")
agg = mec._multi_out_aggregate(ITEM, 0)
check("T1c aggregate not None", agg is not None, f"agg={None if agg is None else agg[0]}")
if agg:
    verdict, detail, _delta = agg
    check("T1d verdict=노이즈", verdict == "노이즈", f"verdict={verdict}")
    labels = [mec._multi_out_label(p) for p in files]
    check("T1e 두 조건 모두 기술", all(l in detail for l in labels), f"labels={labels}")

fixed = dict(ITEM, summary_out="reports/overnight/cg565_recent_k2_fee0.001.json")
check("T2 fixed summary_out → None", mec._multi_out_aggregate(fixed, 0) is None)

plain = {"id": "X", "metric": "fillable_topk_expectancy", "summary_out": None,
         "command": "docker exec c sh -c 'python -u scripts/fillable_topk_expectancy.py "
                    "--json-out /app/reports/overnight/x.json'"}
check("T3 no loop → None", mec._multi_out_aggregate(plain, 0) is None)

print(json.dumps({"result": "PASS" if ok else "FAIL"}))
sys.exit(0 if ok else 1)
