"""
XGBoost Model
Stock direction prediction model using XGBoost.
"""

import xgboost as xgb
import numpy as np
import joblib
import logging
from typing import Dict, Optional

logger = logging.getLogger(__name__)


class XGBoostModel:
    """XGBoost model for stock direction prediction."""

    def __init__(self, n_estimators: int = 800, random_state: int = 42):
        self.model = None
        self.feature_names = []
        self.n_estimators = n_estimators
        self.params = {
            "max_depth": 8,
            "learning_rate": 0.05,
            "subsample": 0.7,
            "colsample_bytree": 0.7,
            "min_child_weight": 3,
            "gamma": 0.1,
            "reg_alpha": 0.1,
            "reg_lambda": 1.0,
            "scale_pos_weight": 1.4,
            "objective": "binary:logistic",
            "eval_metric": "auc",
            "random_state": random_state,
        }
        self.is_trained = False

    def train(self, X_train: np.ndarray, y_train: np.ndarray,
              X_val: Optional[np.ndarray] = None,
              y_val: Optional[np.ndarray] = None,
              sample_weight: Optional[np.ndarray] = None,
              group: Optional[np.ndarray] = None,
              val_group: Optional[np.ndarray] = None,
              objective: Optional[str] = None,
              quantile_alpha: Optional[float] = None) -> Dict:
        """
        Train the XGBoost model.
        
        Args:
            X_train: Training features
            y_train: Training labels (0=down, 1=up)
            X_val: Validation features
            y_val: Validation labels
            sample_weight: 행별 학습 가중치(선택). None(기본) 이면 기존과 동일하게
                           균등 가중으로 학습한다 — 기존 호출 경로는 무변경.
            group: 날짜별 그룹 크기(랭킹 objective 전용). None(기본) 이면 기존과 동일.
            val_group: 검증행의 날짜별 그룹 크기(랭킹 objective 전용).
            objective: 학습 목적함수 덮어쓰기(실험 전용). None(기본) 이면 self.params
                       의 objective 를 그대로 쓴다 → 프로덕션 경로 무변경.
            quantile_alpha: 분위 회귀(reg:quantileerror)의 분위값. None(기본) 이면 params 를
                       건드리지 않는다(프로덕션 무변경). 지정 시 params 사본에만 주입한다.
        
        Returns:
            Training metrics
        """
        params = self.params
        if objective is not None:
            # ⚠ 프로덕션 경로 무변경: objective=None 이면 원본 params 객체를 그대로 쓴다.
            params = dict(self.params)
            params["objective"] = objective
            if str(objective).lower().startswith("rank"):
                # 랭킹 objective 는 eval_metric 'auc' 를 지원하지 않는다(build 에 따라 예외).
                # 채점 AUC 는 어차피 스윕이 sklearn 으로 예측값 위에서 계산한다.
                params["eval_metric"] = "ndcg"
            elif str(objective).lower().startswith("reg:"):
                params["eval_metric"] = "rmse"
        if quantile_alpha is not None:
            if params is self.params:
                params = dict(params)
            params["quantile_alpha"] = float(quantile_alpha)
        dkwargs = {}
        if group is not None:
            # 랭킹 그룹: 학습행을 날짜별 연속 블록으로 나눈다(합 == 행 수, 정렬 전제).
            dkwargs["group"] = np.asarray(group, dtype=np.uint32)
        dtrain = xgb.DMatrix(X_train, label=y_train, weight=sample_weight, **dkwargs)
        evals = [(dtrain, "train")]

        if X_val is not None and y_val is not None:
            vkwargs = {}
            if val_group is not None:
                vkwargs["group"] = np.asarray(val_group, dtype=np.uint32)
            dval = xgb.DMatrix(X_val, label=y_val, **vkwargs)
            evals.append((dval, "eval"))

        self.model = xgb.train(
            params,
            dtrain,
            num_boost_round=self.n_estimators,
            evals=evals,
            early_stopping_rounds=20,
            verbose_eval=False,
        )

        self.is_trained = True

        # Calculate metrics
        train_preds = (self.predict(X_train) > 0.5).astype(int)
        train_acc = np.mean(train_preds == y_train)

        metrics = {"train_accuracy": float(train_acc)}

        if X_val is not None and y_val is not None:
            val_preds = (self.predict(X_val) > 0.5).astype(int)
            val_acc = np.mean(val_preds == y_val)
            metrics["val_accuracy"] = float(val_acc)

        logger.info(f"Training metrics: {metrics}")
        return metrics

    def predict(self, features: np.ndarray) -> np.ndarray:
        """
        Predict probability of upward movement.
        
        Args:
            features: Feature array or matrix
        
        Returns:
            Probability predictions
        """
        if not self.is_trained or self.model is None:
            logger.warning("Model not trained yet")
            return np.full(len(features) if len(features.shape) > 1 else 1, 0.5)

        dmatrix = xgb.DMatrix(features)
        return self.model.predict(dmatrix)

    def predict_single(self, features: np.ndarray) -> Dict:
        """
        Predict for a single stock.
        
        Args:
            features: 1D feature array
        
        Returns:
            Dict with prediction results
        """
        if len(features.shape) == 1:
            features = features.reshape(1, -1)

        prob = float(self.predict(features)[0])

        return {
            "predicted_probability": prob,
            "predicted_direction": "up" if prob > 0.5 else "down",
            "confidence": abs(prob - 0.5) * 2,  # 0~1 scale
        }

    def feature_importance(self) -> Dict:
        """Get feature importance scores."""
        if self.model is None:
            return {}
        importance = self.model.get_score(importance_type="gain")
        total = sum(importance.values())
        return {k: v / total for k, v in sorted(
            importance.items(), key=lambda x: x[1], reverse=True
        )}

    def save(self, path: str):
        """Save model to file."""
        if self.model:
            joblib.dump({"model": self.model, "params": self.params}, path)
            logger.info(f"Model saved to {path}")

    def load(self, path: str):
        """Load model from file."""
        data = joblib.load(path)
        self.model = data["model"]
        self.params = data.get("params", self.params)
        self.is_trained = True
        logger.info(f"Model loaded from {path}")
