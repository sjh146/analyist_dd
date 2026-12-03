#!/usr/bin/env python3
"""CG668-b — 정적 품질 1-피처가 199피처 모델의 돈 엣지를 대체하는가.

동기(실측): CG668 에서 모델 점수의 정체성(id) 성분을 빼면 순기대가 k5 +0.213 → -0.595%p 로
붕괴했다(Δ-0.809, t-1.83). 즉 돈 엣지의 원천은 '정적 종목 순위'다. 그렇다면 정적 품질 지표
하나(quality_roa / quality_score)로 정렬해도 같은 돈이 나오는가? 같다면 199피처 복잡도는
돈에 기여하지 않는다는 뜻이고, 다음 레버는 '더 나은 정적 데이터'다.

as-of: 패널(panel_prod200_v6o_mh)의 행 값은 빌드 시점 as-of 패치가 적용된 값이다 — 날짜 t 행은
t 시점에 알 수 있는 값. 모델 덤프와 (date, code) 로 정확히 조인해 같은 행집합·같은 폴드를 쓴다.
"""
from __future__ import annotations

import argparse
import json

import numpy as np


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", required=True)
    ap.add_argument("--dump", required=True)
    ap.add_argument("--out-prefix", required=True)
    ap.add_argument("--features", default="quality_roa,quality_score")
    a = ap.parse_args()

    p = np.load(a.panel, allow_pickle=True)
    feats = [str(x) for x in p["feature_names"]]
    X = p["X"]
    dates = [str(x) for x in p["dates"]]
    codes = [str(x) for x in p["codes"]]
    idx = {}
    for i, (d, c) in enumerate(zip(dates, codes)):
        idx[(d, c.zfill(6))] = i
    want = [f.strip() for f in a.features.split(",") if f.strip()]
    cols = {f: feats.index(f) for f in want if f in feats}

    rows = []
    with open(a.dump, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            if r.get("y_pred") is None or r.get("fwd_ret") is None:
                continue
            key = (str(r["date"]), str(r["code"]).zfill(6))
            i = idx.get(key)
            if i is None:
                continue
            vals = {}
            ok = True
            for fname, j in cols.items():
                v = float(X[i, j])
                if not np.isfinite(v):
                    ok = False
                    break
                vals[fname] = v
            if not ok:
                continue
            rows.append({"fold": int(r.get("fold") or 0), "date": key[0], "code": key[1],
                         "y_true": r.get("y_true"), "fwd_ret": float(r["fwd_ret"]),
                         "model_score": float(r["y_pred"]), "vals": vals})
    if not rows:
        raise SystemExit("조인된 행이 없습니다")
    with open(a.out_prefix + "_model.jsonl", "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps({"exp": "CG668_mfull", "fold": r["fold"], "date": r["date"],
                                "code": r["code"], "y_true": r["y_true"],
                                "fwd_ret": r["fwd_ret"], "y_pred": r["model_score"]}) + "\n")
    for fname in cols:
        with open(f"{a.out_prefix}_{fname}.jsonl", "w", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps({"exp": f"CG668_{fname}", "fold": r["fold"], "date": r["date"],
                                    "code": r["code"], "y_true": r["y_true"],
                                    "fwd_ret": r["fwd_ret"], "y_pred": r["vals"][fname]}) + "\n")
    print(json.dumps({"rows": len(rows), "sessions": len({r['date'] for r in rows}),
                      "features": list(cols)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
