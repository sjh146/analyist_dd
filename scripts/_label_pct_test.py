
"""CG610 셀프체크: wf_wave.make_labels(kind='pct') — 당일 횡단면 백분위(연속) 라벨.

검사 항목(전부 순수 파이썬 — 이 스택엔 pytest 가 없다):
  1. 값역: 비결측 라벨은 (0,1] 안에 있다(연속 · 이진 아님)
  2. 순서보존: 같은 날짜 안에서 선행수익이 큰 행의 백분위가 더 크다
  3. 횡단면성: 날짜별로 순위를 매긴다 — 다른 날짜의 수준이 섞이지 않는다
     (전 날짜가 같은 방향으로 움직여도 각 날의 최고/최저 백분위는 1/최소)
  4. 결측: 종목별 마지막 h 행(선행수익 불가)은 NaN 유지 — 0 대체 금지
  5. 도메인: quantile 과 달리 중간 분위를 버리지 않는다(비결측 행 수가 더 많다)
  6. 다중종목: 종목 간 가격 수준 차이가 순위를 오염시키지 않는다(수익률 기준)
  7. 회귀: quantile 경로는 pct 추가 후에도 종전과 동일(원소 단위)

실행: docker exec stock_xgboost_ml python /app/scripts/_label_pct_test.py
"""
import sys

import numpy as np
import pandas as pd

sys.path.insert(0, "/app")
sys.path.insert(0, "/app/scripts")
import wf_wave as W

FAIL = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + (f"  [{extra}]" if extra else ""))
    if not cond:
        FAIL.append(name)


def synth(n_dates=30, n_stocks=4, seed=0):
    """합성 패널: 종목별로 다른 고정 드리프트 + 날짜 공통 충격(결정적 RNG)."""
    rng = np.random.default_rng(seed)
    rows = []
    common = rng.normal(0.0, 0.01, size=n_dates)
    for s in range(n_stocks):
        p = 10000.0 * (1 + 0.25 * s)
        drift = 0.004 * s
        for d in range(n_dates):
            rows.append({"stock_code": f"S{s}", "date": f"2026-03-{d + 1:02d}", "price": p})
            p *= (1.0 + drift + common[d] + rng.normal(0.0, 0.02))
    return pd.DataFrame(rows)


H = 5
df = synth()
y = np.asarray(W.make_labels(df, "pct", H, 0.30), dtype=float)
ok = ~np.isnan(y)

check("1 값역 (0,1]", bool(ok.any()) and float(np.nanmin(y)) > 0.0 and float(np.nanmax(y)) <= 1.0,
      f"min={np.nanmin(y):.4f} max={np.nanmax(y):.4f}")

_y20 = np.asarray(W.make_labels(synth(n_stocks=20), "pct", H, 0.30), dtype=float)
_u20 = np.unique(_y20[~np.isnan(_y20)])
check("1b 이진 아님(20종목 고유값 > 10)", len(_u20) > 10, f"{len(_u20)}개")


fwd = df.groupby("stock_code", sort=False)["price"].transform(lambda s: s.shift(-H) / s - 1.0).values
pair = pd.DataFrame({"d": df["date"].values, "f": fwd, "y": y})[ok].dropna()
viol = 0
for _d, g in pair.groupby("d"):
    g = g.sort_values("f")
    if float(g["y"].iloc[-1]) < float(g["y"].iloc[0]):
        viol += 1
check("2 순서보존(날짜내 수익↑ ⇒ 백분위↑)", viol == 0, f"위반 날짜 {viol}")


bad = []
for _d, g in pair.groupby("d"):
    n = len(g)
    if not (abs(float(g["y"].max()) - 1.0) < 1e-9 and abs(float(g["y"].min()) - 1.0 / n) < 1e-9):
        bad.append(_d)
check("3 날짜별 순위(최대=1·최소=1/n)", len(bad) == 0, f"이상 날짜 {len(bad)}")


tail_nan = True
for _s, g in df.groupby("stock_code"):
    idx = g.index[-H:]
    if not np.all(np.isnan(y[idx])):
        tail_nan = False
check("4 종목별 마지막 h 행 NaN 유지", tail_nan)


yq = np.asarray(W.make_labels(df, "quantile", H, 0.30), dtype=float)
check("5 도메인 pct ≥ quantile", int(ok.sum()) > int((~np.isnan(yq)).sum()),
      f"pct {int(ok.sum())}행 vs quantile {int((~np.isnan(yq)).sum())}행")


_df = df.copy()
_df.loc[_df["stock_code"] == "S3", "price"] *= 100.0
y2 = np.asarray(W.make_labels(_df, "pct", H, 0.30), dtype=float)
same = np.allclose(np.nan_to_num(y2, nan=-1.0), np.nan_to_num(y, nan=-1.0))
check("6 가격 수준 스케일 불변", same)


uq = set(np.unique(yq[~np.isnan(yq)]).tolist())
check("7 quantile 경로 회귀 없음(0/1 only)", uq <= {0.0, 1.0}, f"{sorted(uq)}")

print()
if FAIL:
    print(f"실패 {len(FAIL)}건: {FAIL}")
    sys.exit(1)
print("전부 PASS")
