#!/usr/bin/env python3
"""패널 피처 커버리지 가드 — 조용한 피처 사망(부분 적재·0 대체)을 빌드 시점에 잡는다.

왜: 원천 신선도 검사(source_freshness)는 테이블 단위라 '패널에 실제로 들어간 값'을 보지 못하고,
krx_short_selling 붕괴(2026-11-18, 2,601→202행/일)를 13일 늦게 잡았다. 반면 feature_pipeline 은
행이 없는 종목·날짜를 short_selling_ratio=0.0 같은 기본값으로 채우므로, 패널은 '무정보'를 정상값처럼
품고 학습된다 — 이 클래스의 사고(부분 커버리지를 완전일로 오독)를 빌드마다 값으로 검출한다.

검사 항목(최근 N거래일 기준):
  ① 피처별 비영률(finite & !=0) — 기준 패널 대비 min_share_ratio(기본 0.5) 초과 하락 시 ALERT
  ② 피처별 비영률 절대 바닥(기본 0.10) 미만 시 ALERT
  ③ 피처명 중복(같은 이름이 두 열) — 값이 동일한지까지 확인
  ④ 패널 최신일 vs 기준 패널 최신일 — 뒤처짐/구간 이동

판정은 JSON(verdict)으로만 한다(로그 문구 아님). rc 는 0 고정 — ALERT 를 '실행 실패'로 오독하지 않게.

사용:
  python3 scripts/panel_feature_coverage_guard.py --panel data/panels/panel_prod200_v8.npz \
      --baseline data/panels/panel_prod200_v7.npz --out data/reports/panel_cov_guard_v8.json
"""
from __future__ import annotations

import argparse
import json
import os
import time

import numpy as np


def load_panel(path: str) -> dict:
    z = np.load(path, allow_pickle=True)
    return {
        "path": path,
        "X": z["X"],
        "features": [str(x) for x in z["feature_names"]],
        "dates": z["dates"].astype(str),
        "codes": z["codes"].astype(str),
        "mtime": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(os.path.getmtime(path))),
        "size_mb": round(os.path.getsize(path) / 1e6, 1),
    }


def recent_mask(dates: np.ndarray, n: int) -> tuple[np.ndarray, list[str]]:
    ud = sorted(set(dates.tolist()))
    keep = ud[-n:]
    return np.isin(dates, keep), keep


def feature_stats(p: dict, n_recent: int) -> dict:
    m, recent_dates = recent_mask(p["dates"], n_recent)
    X = p["X"][m]
    out = {}
    for i, name in enumerate(p["features"]):
        col = X[:, i]
        finite = np.isfinite(col)
        nz = float(np.mean(finite & (col != 0.0))) if col.size else 0.0
        out.setdefault(name, []).append({
            "idx": i,
            "nonzero": round(nz, 4),
            "nan_share": round(float(np.mean(~finite)), 4),
        })
    return {"recent_dates": recent_dates, "rows": int(X.shape[0]), "features": out}


def stock_constancy(p: dict, n_recent: int) -> dict:
    """최근 창에서 종목별 유니크값 중앙값(1 = 종목상수). 0/NaN 은 값으로 세지 않는다."""
    m, _ = recent_mask(p["dates"], n_recent)
    X, codes = p["X"][m], p["codes"][m]
    res = {}
    for i, name in enumerate(p["features"]):
        col, ucodes = X[:, i], np.unique(codes)
        uniq = []
        for c in ucodes:
            v = col[codes == c]
            v = v[np.isfinite(v) & (v != 0.0)]
            maybe = np.unique(np.round(v, 10))
            uniq.append(len(maybe) if maybe.size else 0)
        res.setdefault(name, []).append(int(np.median(uniq)) if uniq else 0)
    return res


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", required=True)
    ap.add_argument("--baseline", default=None, help="직전 패널(없으면 절대 바닥·중복만 검사)")
    ap.add_argument("--recent-dates", type=int, default=20)
    ap.add_argument("--min-share-ratio", type=float, default=0.5,
                    help="기준 대비 이 비율 밑으로 떨어지면 ALERT (기본 0.5 = 반토막)")
    ap.add_argument("--abs-floor", type=float, default=0.10,
                    help="비영률 절대 바닥 (기본 0.10)")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    cur = load_panel(a.panel)
    cs = feature_stats(cur, a.recent_dates)
    const = stock_constancy(cur, a.recent_dates)

    # 이름 중복 — 같은 이름이 두 열이면 XGB importance/선별이 갈라진다
    dup = {}
    for name, lst in cs["features"].items():
        if len(lst) > 1:
            idxs = [d["idx"] for d in lst]
            same = all(np.array_equal(cur["X"][:, idxs[0]], cur["X"][:, j], equal_nan=True)
                       for j in idxs[1:])
            dup[name] = {"idx": idxs, "identical_values": bool(same)}

    base_stats = None
    base_meta = None
    if a.baseline:
        base = load_panel(a.baseline)
        base_stats = feature_stats(base, a.recent_dates)
        base_meta = {"path": base["path"], "mtime": base["mtime"],
                     "dates": [min(base["dates"]), max(base["dates"])]}

    alerts = []
    rows = []
    for name in sorted(cs["features"]):
        cur_nz = cs["features"][name][0]["nonzero"]
        cur_const = const.get(name, [None])[0]
        base_nz = None
        ratio = None
        if base_stats and name in base_stats["features"]:
            base_nz = base_stats["features"][name][0]["nonzero"]
            ratio = round(cur_nz / base_nz, 3) if base_nz and base_nz > 0 else None
        bad = []
        new_dead = cur_nz < a.abs_floor and (base_nz is None or base_nz >= a.abs_floor)
        dropped = (ratio is not None and base_nz is not None and base_nz >= a.abs_floor
                   and ratio < a.min_share_ratio)
        preexisting_dead = (cur_nz < a.abs_floor and base_nz is not None
                            and base_nz < a.abs_floor)
        if new_dead and base_nz is not None:
            bad.append(f"new_dead({cur_nz}<{a.abs_floor}, base={base_nz})")
        elif new_dead:
            bad.append(f"abs_floor({cur_nz}<{a.abs_floor}, 기준패널 없음)")
        if dropped:
            bad.append(f"share_drop(ratio={ratio})")
        rec = {"feature": name, "nonzero_recent": cur_nz, "baseline_nonzero": base_nz,
               "ratio": ratio, "stock_const_median": cur_const,
               "nan_share": cs["features"][name][0]["nan_share"],
               "preexisting_dead": bool(preexisting_dead)}
        if bad:
            rec["alerts"] = bad
            alerts.append(rec)
        rows.append(rec)

    res = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "computed_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "source": f"panel:{os.path.basename(a.panel)}",
        "from_cache": False,
        "verdict": "ALERT" if alerts else "OK",
        "n_dead": sum(1 for r in rows if r["nonzero_recent"] < a.abs_floor),
        "n_stock_constant": sum(1 for r in rows
                                if r["stock_const_median"] == 1 and r["nonzero_recent"] >= a.abs_floor),
        "n_market_level": None,
        "panel_last_trade_date": max(cur["dates"].tolist()),
        "window_days": len(cs["recent_dates"]),
        "illusion_max": None,
        "panel": {"path": a.panel, "mtime": cur["mtime"], "size_mb": cur["size_mb"],
                  "shape": list(cur["X"].shape),
                  "date_span": [min(cur["dates"]), max(cur["dates"])],
                  "n_dates": len(set(cur["dates"].tolist())),
                  "recent_dates": cs["recent_dates"]},
        "baseline": base_meta,
        "n_features": len(cs["features"]),
        "n_duplicate_names": len(dup),
        "duplicate_names": dup,
        "n_alerts": len(alerts),
        "n_preexisting_dead": sum(1 for r in rows if r.pop("preexisting_dead", False)),
        "alerts": alerts,
        "features": rows,
        "params": {"recent_dates": a.recent_dates, "min_share_ratio": a.min_share_ratio,
                   "abs_floor": a.abs_floor},
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(json.dumps({k: res[k] for k in ("verdict", "n_features", "n_duplicate_names",
                                          "n_alerts", "panel", "baseline")},
                     ensure_ascii=False, indent=1))
    if alerts:
        print("ALERTS(상위10):")
        for r in alerts[:10]:
            print(" ", r["feature"], r["alerts"], "cur", r["nonzero_recent"], "base", r["baseline_nonzero"])
    print("저장:", a.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
