"""CG626 회귀 검사 — 서비스 주간 재학습이 서빙 모델/champion 을 건드리지 않는가.

실측 배경(2026-12-01 20:00 KST, stock_xgboost_ml):
  · XGBoostMLService.train_model() 이 self.model(서빙 인스턴스)을 직접 학습 → 예측 점수가 조용히 바뀜
  · 학습 종료 시 champion/xgboost_model.pkl 을 덮어씀 → 승격 게이트(champion_promote) 우회
  · 단일 스레드 스케줄 루프를 60시간 붙잡음 → 04:00 KST 일일 예측 잡 결손(거래일 2일)

실행(컨테이너 안, pytest 불필요):
  docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/_cg626_retrain_guard_check.py'
"""
import os
import sys
import tempfile
import threading
import types

sys.path.insert(0, "/app")

from app import main as ml_main  # noqa: E402


def _stub_service(champ_dir: str, has_pkl: bool):
    svc = object.__new__(ml_main.XGBoostMLService)
    if has_pkl:
        with open(os.path.join(champ_dir, "xgboost_model.pkl"), "wb") as f:
            f.write(b"frozen")
    saved = {}

    class _Trainer:
        def prepare_training_data(self):
            return ("X", "Xv", "y", "yv")

        def train(self, model, *a, **k):
            saved["trained_model"] = model
            return {"roc_auc": 0.51}

    class _Model:
        def save(self, path):
            saved["saved_path"] = path
            with open(path, "wb") as f:
                f.write(b"new")

    class _Ver:
        def save_model_version(self, **k):
            saved["version"] = k

    svc.config = types.SimpleNamespace(MODEL_PATH=champ_dir, MODEL_VERSION="test")
    svc.trainer = _Trainer()
    svc.model_manager = _Ver()
    svc.model = object()          # 서빙 인스턴스 — 학습에 재사용되면 안 된다
    svc._train_lock = threading.Lock()
    svc._retrain_thread = None
    return svc, saved


def check_deployed_never_overwrites():
    with tempfile.TemporaryDirectory() as d:
        champ = os.path.join(d, "champion")
        os.makedirs(champ)
        svc, saved = _stub_service(champ, has_pkl=True)
        orig = ml_main.XGBoostModel
        ml_main.XGBoostModel = lambda *a, **k: types.SimpleNamespace(save=lambda p: (saved.__setitem__("saved_path", p), open(p, "wb").write(b"new")))
        try:
            svc.train_model()
        finally:
            ml_main.XGBoostModel = orig
        assert saved["trained_model"] is not svc.model, "서빙 인스턴스를 학습에 재사용했다"
        out_dir = os.path.dirname(os.path.abspath(saved["saved_path"]))
        assert out_dir != os.path.abspath(champ), "재학습이 champion/ 을 덮었다(게이트 우회)"
        assert os.path.basename(out_dir).startswith("cand_service_"), out_dir
        with open(os.path.join(champ, "xgboost_model.pkl"), "rb") as f:
            assert f.read() == b"frozen", "champion 파일이 변경됐다"


def check_bootstrap_writes_champion():
    with tempfile.TemporaryDirectory() as d:
        champ = os.path.join(d, "champion")
        os.makedirs(champ)
        svc, saved = _stub_service(champ, has_pkl=False)
        orig = ml_main.XGBoostModel
        ml_main.XGBoostModel = lambda *a, **k: types.SimpleNamespace(save=lambda p: (saved.__setitem__("saved_path", p), open(p, "wb").write(b"new")))
        try:
            svc.train_model()
        finally:
            ml_main.XGBoostModel = orig
        assert os.path.dirname(os.path.abspath(saved["saved_path"])) == os.path.abspath(champ)


def check_launch_is_background():
    svc = object.__new__(ml_main.XGBoostMLService)
    svc._train_lock = threading.Lock()
    svc._retrain_thread = None
    seen, done = {}, threading.Event()

    def _fake():
        seen["thread"] = threading.current_thread().name
        done.set()

    svc.train_model = _fake
    svc._launch_retrain()                      # 즉시 반환해야 한다
    assert done.wait(5.0), "재학습 스레드가 시작되지 않았다"
    assert seen["thread"] == "scheduled-retrain", seen


if __name__ == "__main__":
    checks = [check_deployed_never_overwrites, check_bootstrap_writes_champion, check_launch_is_background]
    failed = 0
    for fn in checks:
        try:
            fn()
            print(f"PASS {fn.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {fn.__name__}: {e}")
    print(f"{len(checks) - failed}/{len(checks)} PASS")
    sys.exit(1 if failed else 0)
