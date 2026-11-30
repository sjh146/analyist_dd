#!/usr/bin/env python3
"""_cg611_quantile_test.py — CG611: 분위 회귀 경로 회귀 테스트(컨테이너 내부에서 실행).

검증:
  1) objective=None(기본) 경로는 params 를 건드리지 않는다(프로덕션 무변경) — quantile_alpha 미주입.
  2) objective='reg:quantileerror' + quantile_alpha=0.2 는 학습이 성공하고 예측이 상수가 아니다.
  3) quantile_alpha 만 주고 objective 를 안 주면 params 사본에만 alpha 가 붙고 원본은 불변.
  4) train_seed_soft 가 objective/quantile_alpha 를 학습기까지 전달한다(시그니처 배선).

실행: docker exec stock_xgboost_ml python /app/scripts/_cg611_quantile_test.py
"""
import inspect
import sys

import numpy as np

sys.path.insert(0, "/app")

from app.models.xgboost_model import XGBoostModel  # noqa: E402

rng = np.random.default_rng(7)
n, p = 400, 6
X = rng.normal(size=(n, p))
y = (X[:, 0] + 0.5 * X[:, 1] + rng.normal(scale=0.5, size=n)).astype(float)
yb = (y > 0).astype(int)

fails = []


def check(name, cond, msg=""):
    print(f"  [{'PASS' if cond else 'FAIL'}] {name}" + (f" — {msg}" if msg else ""))
    if not cond:
        fails.append(name)


print("1) 기본 경로 무변경")
m = XGBoostModel()
before = dict(m.params)
m.train(X[:300], yb[:300], X[300:], yb[300:])
check("기본 경로 objective 불변", m.params["objective"] == "binary:logistic",
      m.params["objective"])
check("기본 경로 quantile_alpha 미주입", "quantile_alpha" not in m.params, str(sorted(m.params)))
check("기본 경로 params 비트동일", before == m.params, "params 객체가 수정됨")

print("2) 분위 회귀 학습(alpha 0.2)")
m2 = XGBoostModel()
m2.train(X[:300], y[:300], X[300:], y[300:], objective="reg:quantileerror", quantile_alpha=0.2)
pred = np.asarray(m2.predict(X[300:]), dtype=float).reshape(-1)
check("분위회귀 학습 성공", m2.is_trained)
check("분위회귀 예측 비상수", float(pred.std()) > 1e-6, f"std={pred.std():.5f}")
check("분위회귀 alpha 예측이 평균 예측보다 낮다",
      float(pred.mean()) < float(y[300:].mean()),
      f"pred_mean={pred.mean():.3f} y_mean={y[300:].mean():.3f}")
check("분위회귀 후 원본 eval_metric 불변", m2.params.get("eval_metric") == "auc", "원본 params 는 불변이어야 함")

print("3) alpha 만 지정 → 원본 params 불변")
m3 = XGBoostModel()
orig = dict(m3.params)
m3.train(X[:300], yb[:300], X[300:], yb[300:], quantile_alpha=0.3)
check("alpha 만 지정 시 원본 params 불변", orig == m3.params, "원본이 오염됨")

print("4) 시그니처·config 배선")
import wf_label_sweep as W  # noqa: E402
sig = inspect.signature(W.train_seed_soft)
check("train_seed_soft 에 objective 인자", "objective" in sig.parameters, str(sig))
check("train_seed_soft 에 quantile_alpha 인자", "quantile_alpha" in sig.parameters, str(sig))
cfg = next((c for c in W.CONFIGS if c.get("id") == "CG611_q20_h5"), None)
check("CG611_q20_h5 arm 등록", cfg is not None, "")
if cfg:
    check("CG611 arm objective", cfg.get("objective") == "reg:quantileerror", str(cfg.get("objective")))
    check("CG611 arm alpha", float(cfg.get("quantile_alpha") or 0) == 0.2, str(cfg.get("quantile_alpha")))
    check("CG611 arm 단일학습기", set((cfg.get("ens") or {}).get("skip") or []) == {"lightgbm", "catboost"},
          str(cfg.get("ens")))

print(f"\n{'ALL PASS' if not fails else 'FAIL: ' + ', '.join(fails)} ({len(fails)} fail)")
sys.exit(0 if not fails else 1)
