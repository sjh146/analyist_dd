#!/usr/bin/env python3
"""_cg683_nmf_screen — news_mention_features 가 '새 축'인지 '유동성 대리'인지 단변량으로 가른다.

WHY (CG683, 2026-12-05 엔지니어): 미배선 원천 스윕(CG682)이 처음으로 '조기스크린 가능' 후보로
news_mention_features(68일·194종목·커버 0.97)를 지목했다. 그러나 과거 CG249 에서 '관심도' 축이
유동성 대리로 판명됐으므로, 패널 패처를 구현(수 시간)하기 전에 **단변량 AUC/IC + 유동성 통제**로
신규성부터 가른다. 패널 빌드 없이 분 단위로 끝나는 판정이다.

원칙:
  · 피처는 D일 값, 라벨은 D→D+h 종가 수익률(시장상대 중앙값 분할) — 미래 정보 없음.
  · 종목 교집합 = 학습 유니버스 파일(기본 data/kis/train_universe_200.txt).
  · 날짜당 종목 < 30 이면 그 날짜는 버린다(표본 게이트).
  · AUC 는 '당일 횡단면에서 상위 절반(시장상대 중앙값 초과)' 라벨에 대한 단일피처 AUC.
  · 유동성 통제 = 당일 log(trading_value) 순위로 설명되는 부분을 제거한 뒤의 잔차 IC.

사용:
  set -a; . ./.env; set +a
  POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5434 /usr/bin/python3 scripts/_cg683_nmf_screen.py \
      --start 2026-08-19 --end 2026-11-26 --horizons 1,5 --json data/reports/cg683_nmf_screen.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import date

import numpy as np
import psycopg2

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEATURES = ["mention_7d", "mention_30d", "mention_90d"]


def _ranks(a: np.ndarray) -> np.ndarray:
    order = np.argsort(a, kind="mergesort")
    r = np.empty(len(a), dtype=float)
    r[order] = np.arange(1, len(a) + 1, dtype=float)
    uniq, inv, cnt = np.unique(a, return_inverse=True, return_counts=True)
    if (cnt > 1).any():
        sums = np.zeros(len(uniq))
        np.add.at(sums, inv, r)
        r = (sums / cnt)[inv]
    return r


def spearman(x, y) -> float:
    if len(x) < 5:
        return float("nan")
    rx, ry = _ranks(x), _ranks(y)
    rx = rx - rx.mean()
    ry = ry - ry.mean()
    den = np.sqrt((rx ** 2).sum() * (ry ** 2).sum())
    return float("nan") if den == 0 else float((rx * ry).sum() / den)


def auc(score, label) -> float:
    """라벨 1/0 에 대한 단일피처 AUC (순위 기반, 타이 0.5)."""
    n1 = int(label.sum())
    n0 = len(label) - n1
    if n1 == 0 or n0 == 0:
        return float("nan")
    r = _ranks(np.asarray(score, dtype=float))
    return float((r[label == 1].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0))


def residual_on(x, z):
    """x 를 z(순위)에 회귀한 잔차 — 유동성 통제용."""
    if len(x) < 5:
        return x
    rx, rz = _ranks(np.asarray(x, float)), _ranks(np.asarray(z, float))
    rz = rz - rz.mean()
    den = float((rz ** 2).sum())
    if den == 0:
        return rx
    beta = float((rx * rz).sum()) / den
    return rx - beta * rz


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--start", required=True)
    ap.add_argument("--end", required=True)
    ap.add_argument("--horizons", default="1,5")
    ap.add_argument("--stocks-file", default=os.path.join(PROJ, "data/kis/train_universe_200.txt"))
    ap.add_argument("--min-codes-per-day", type=int, default=30)
    ap.add_argument("--json", default="")
    args = ap.parse_args()

    codes = [c.strip() for c in open(args.stocks_file) if c.strip()]
    horizons = [int(h) for h in args.horizons.split(",")]
    conn = psycopg2.connect(host=os.environ.get("POSTGRES_HOST", "127.0.0.1"),
                            port=int(os.environ.get("POSTGRES_PORT", "5434")),
                            user=os.environ.get("POSTGRES_USER", "stock_user"),
                            password=os.environ.get("POSTGRES_PASSWORD", ""),
                            dbname=os.environ.get("POSTGRES_DB", "stock_trading"))
    cur = conn.cursor()

    # 가격: end 이후 최대 20거래일 여유까지 읽어 forward return 계산
    cur.execute("""
        SELECT stock_code, trade_date, close_price, trading_value
          FROM market_data
         WHERE stock_code = ANY(%s) AND trade_date >= %s::date - interval '10 days'
         ORDER BY trade_date""", (codes, args.start))
    px: dict[str, list] = {}
    for c, d, close, tv in cur.fetchall():
        px.setdefault(c, []).append((d, float(close) if close else None, float(tv or 0)))
    idx = {c: {d: i for i, (d, _, _) in enumerate(v)} for c, v in px.items()}

    cur.execute(f"""
        SELECT stock_code, trade_date, {', '.join(FEATURES)}
          FROM news_mention_features
         WHERE stock_code = ANY(%s) AND trade_date BETWEEN %s AND %s""",
                (codes, args.start, args.end))
    rows = cur.fetchall()
    cur.execute("SELECT min(trade_date), max(trade_date) FROM news_mention_features")
    fmin, fmax = cur.fetchone()

    start, end = date.fromisoformat(args.start), date.fromisoformat(args.end)
    by_date: dict = {}
    for r in rows:
        c, d = r[0], r[1]
        if not (start <= d <= end):
            continue
        by_date.setdefault(d, []).append((c, r[2:]))

    out = {"metric": "nmf_screen", "start": args.start, "end": args.end,
           "source_span": [str(fmin), str(fmax)], "n_universe": len(codes),
           "n_rows": len(rows), "n_dates_loaded": len(by_date),
           "skipped_dates": {}, "features": {}, "generated_at": None}
    for h in horizons:
        per = {f: {"auc": [], "ic": [], "ic_ctrl": [], "rho_liq": []} for f in FEATURES}
        used_dates = 0
        for d in sorted(by_date):
            xs, ys, tv, rows_used = [], [], [], 0
            for code, vals in by_date[d]:
                v = px.get(code)
                i = idx.get(code, {}).get(d)
                if v is None or i is None or i + h >= len(v):
                    continue
                c0, c1 = v[i][1], v[i + h][1]
                if not c0 or not c1 or c0 <= 0:
                    continue
                xs.append([float(x) for x in vals])
                ys.append(c1 / c0 - 1.0)
                tv.append(v[i][2])
            if len(ys) < args.min_codes_per_day:
                out["skipped_dates"][str(d)] = len(ys)
                continue
            used_dates += 1
            y = np.asarray(ys)
            med = float(np.median(y))
            lab = (y > med).astype(int)
            for k, f in enumerate(FEATURES):
                x = np.asarray([r[k] for r in xs], dtype=float)
                if np.nanstd(x) == 0:
                    continue
                a = auc(x, lab)
                if not np.isnan(a):
                    per[f]["auc"].append(a)
                ic = spearman(x, y)
                if not np.isnan(ic):
                    per[f]["ic"].append(ic)
                    per[f]["ic_ctrl"].append(spearman(residual_on(x, tv), y))
                per[f]["rho_liq"].append(spearman(x, np.log1p(np.asarray(tv))))
        for f in FEATURES:
            s = per[f]
            res = {"n_dates": len(s["auc"]), "rows": None}
            if s["auc"]:
                a = np.asarray(s["auc"])
                res.update({"auc_mean": round(float(a.mean()), 4),
                            "auc_std": round(float(a.std(ddof=1)), 4) if len(a) > 1 else None,
                            "auc_min": round(float(a.min()), 4), "auc_max": round(float(a.max()), 4),
                            "auc_delta_from_half": round(float(a.mean()) - 0.5, 4),
                            "auc_win_rate": round(float((a > 0.5).mean()), 3)})
            if s["ic"]:
                ic = np.asarray(s["ic"])
                se = float(ic.std(ddof=1) / np.sqrt(len(ic))) if len(ic) > 1 else float("nan")
                icc = np.asarray(s["ic_ctrl"])
                res.update({"ic_mean": round(float(ic.mean()), 4),
                            "ic_t": round(float(ic.mean() / se), 2) if se and not np.isnan(se) else None,
                            "ic_ctrl_mean": round(float(icc.mean()), 4) if len(icc) else None,
                            "rho_liq_mean": round(float(np.nanmean(s["rho_liq"])), 3)})
            out["features"][f"{f}_h{h}"] = res
        out[f"n_dates_used_h{h}"] = used_dates

    out["generated_at"] = date.today().isoformat()
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if args.json:
        path = args.json if os.path.isabs(args.json) else os.path.join(PROJ, args.json)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(out, fh, ensure_ascii=False, indent=1)
        print(f"→ {path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
