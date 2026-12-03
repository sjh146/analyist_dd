#!/usr/bin/env python3
"""패널(npz) 입력에서 피처별 '비영률'을 날짜별로 재는 읽기 전용 도구.

왜 필요한가(2026-12-04 실측): 원천 테이블의 행수가 정상인데도 패널 입력에서는
피처가 0 으로 대체될 수 있고(feature_pipeline 의 결측 0-fill), 반대로 테이블 전종목
기준 커버리지가 낮아도 **패널 유니버스**는 정상일 수 있다. 신선도 경보는 전종목
기준이라 오탐/미탐이 모두 난다 — 패널 영향은 반드시 패널 코드집합으로 재야 한다.

사용:
  python3 scripts/panel_feature_density.py \
      --panel services/xgboost-ml/app/models/wf/panel_prod200_d25p200_1203c.npz \
      --features short_selling_ratio,ppl_yoy,event_level_20d [--json out.json]

출력: 피처별 날짜별 비영률(nonzero/rows) + 구간 요약(min/median/max) + 코드 수.
"""
import argparse
import json
import statistics

import numpy as np


def load_panel(path):
    z = np.load(path, allow_pickle=True)
    names = [str(n) for n in z["feature_names"]]
    return names, z["X"], [str(d) for d in z["dates"]], [str(c) for c in z["codes"]]


def density(names, X, dates, features):
    out = {}
    for f in features:
        if f not in names:
            out[f] = {"present": False}
            continue
        col = X[:, names.index(f)].astype(float)
        per_date = {}
        for d, v in zip(dates, col):
            b = per_date.setdefault(d, [0, 0])
            b[1] += 1
            if v != 0.0 and np.isfinite(v):
                b[0] += 1
        rates = {d: round(nz / max(1, n), 4) for d, (nz, n) in sorted(per_date.items())}
        vals = sorted(rates.values())
        out[f] = {
            "present": True,
            "per_date": rates,
            "n_dates": len(vals),
            "min": vals[0] if vals else None,
            "median": round(statistics.median(vals), 4) if vals else None,
            "max": vals[-1] if vals else None,
        }
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", required=True)
    ap.add_argument("--features", default="short_selling_ratio")
    ap.add_argument("--json", default=None, help="결과를 JSON 으로 저장할 경로")
    ap.add_argument("--quiet", action="store_true")
    a = ap.parse_args()

    names, X, dates, codes = load_panel(a.panel)
    feats = [f.strip() for f in a.features.split(",") if f.strip()]
    res = {
        "panel": a.panel,
        "rows": int(X.shape[0]),
        "n_features": len(names),
        "n_codes": len(set(codes)),
        "date_min": min(dates) if dates else None,
        "date_max": max(dates) if dates else None,
        "features": density(names, X, dates, feats),
    }
    if not a.quiet:
        print(f"panel {a.panel} rows={res['rows']} codes={res['n_codes']} "
              f"dates={res['date_min']}~{res['date_max']}")
        for f, d in res["features"].items():
            if not d["present"]:
                print(f"  {f}: 패널에 없음")
                continue
            print(f"  {f}: 비영률 min={d['min']} median={d['median']} max={d['max']} "
                  f"({d['n_dates']} dates)")
            for dt, r in d["per_date"].items():
                print(f"    {dt} {r:.3f}")
    if a.json:
        with open(a.json, "w", encoding="utf-8") as fh:
            json.dump(res, fh, ensure_ascii=False, indent=1)
        print(f"저장: {a.json}")


if __name__ == "__main__":
    main()
