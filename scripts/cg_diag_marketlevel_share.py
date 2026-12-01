"""진단: 배포 챔피언의 게인 중 '날짜 내 상수(시장레벨)' 성분 비중.

날짜 내에서 종목 간 값이 같은 피처는 그날의 횡단면 순위를 바꿀 수 없다 →
횡단면(종목 선별) 과제에서는 기여가 0 이고, pooled AUC 를 '날짜 간' 효과로 부풀린다.
"""
from __future__ import annotations

import json
import pickle

import numpy as np

PANEL = "app/models/wf/panel_prod200_v6o.npz"
CHAMP = "app/models/champion"
OUT = "reports/overnight/cg_diag_marketlevel_share.json"


def main() -> int:
    names = json.load(open(f"{CHAMP}/feature_names.json"))
    model = pickle.load(open(f"{CHAMP}/xgboost_model.pkl", "rb"))
    booster = model.get("model") if isinstance(model, dict) else model
    if hasattr(booster, "get_booster"):
        booster = booster.get_booster()
    raw = booster.get_score(importance_type="gain")
    gain = {}
    for k, v in raw.items():
        if k.startswith("f") and k[1:].isdigit():
            i = int(k[1:])
            gain[names[i] if i < len(names) else k] = v
        else:
            gain[k] = v
    total = sum(gain.values()) or 1.0

    z = np.load(PANEL, allow_pickle=True)
    X, fn, dates = z["X"], [str(x) for x in z["feature_names"]], np.array([str(d) for d in z["dates"]])
    udates = sorted(set(dates.tolist()))
    mkt = set()
    ratio = {}
    for j, f in enumerate(fn):
        col = X[:, j]
        const_days = 0
        for d in udates:
            v = col[dates == d]
            if len(v) > 1 and np.allclose(v, v[0], equal_nan=True):
                const_days += 1
        r = const_days / len(udates)
        ratio[f] = round(r, 4)
        if r >= 0.9:
            mkt.add(f)

    mkt_share = sum(gain.get(f, 0.0) for f in mkt) / total * 100.0
    top_share = sum(sorted(gain.values(), reverse=True)[:20]) / total * 100.0
    in_top20 = [f for f, _ in sorted(gain.items(), key=lambda kv: kv[1], reverse=True)[:20]]
    out = {
        "panel": PANEL,
        "n_features_panel": len(fn),
        "n_market_level": len(mkt),
        "champ_gain_share_market_level_pct": round(mkt_share, 3),
        "champ_gain_share_top20_pct": round(top_share, 3),
        "top20_market_level_count": sum(1 for f in in_top20 if f in mkt),
        "market_level_features": sorted(mkt),
        "top20": [[f, round(gain[f] / total * 100, 3), ratio.get(f)] for f in in_top20],
    }
    with open(OUT, "w") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(json.dumps(out, ensure_ascii=False, indent=2)[:3000])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
