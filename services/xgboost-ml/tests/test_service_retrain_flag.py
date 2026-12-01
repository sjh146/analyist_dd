"""CG628: 서비스 주간 재학습 스위치(ML_SERVICE_RETRAIN) 회귀 테스트.

서비스는 추론 전용이어야 한다 — 재학습은 wf_* 후보 파이프라인 + champion_promote
경로로만. 여기서는 ① 플래그 파싱 ② run_scheduled 가 플래그에 따라 재학습 잡을
등록/미등록하는지를 실제 스케줄러 대신 기록기로 검증한다(DB·모델 불필요).

컨테이너에 pytest 가 없으므로 stdlib unittest 로 작성한다:
  docker exec stock_xgboost_ml sh -c 'cd /app && python -m unittest tests.test_service_retrain_flag -v'
"""

import os
import types
import unittest

from app import main as main_mod
from app.config import _flag
from app.main import XGBoostMLService


class _StopLoop(Exception):
    pass


def _noop_initialize(self):
    pass


def _noop_run_predictions(self):
    pass


def _noop_launch_retrain(self):
    pass


class _FakeSchedule:
    """schedule 라이브러리의 체이닝 API 최소 대역."""

    def __init__(self):
        self.jobs = []
        self._n = None
        self._at = None

    def every(self, n=None):
        self._n = n
        return self

    @property
    def day(self):
        return self

    @property
    def days(self):
        return self

    def at(self, t):
        self._at = t
        return self

    def do(self, fn):
        self.jobs.append((self._n, self._at, fn))
        return self

    def run_pending(self):
        pass


def _run_with_flag(enabled):
    fake = _FakeSchedule()
    orig_schedule, orig_sleep = main_mod.schedule, main_mod.time.sleep
    main_mod.schedule = fake

    def _boom(*_a, **_k):
        raise _StopLoop()

    main_mod.time.sleep = _boom
    try:
        svc = object.__new__(XGBoostMLService)
        svc.config = types.SimpleNamespace(
            SERVICE_RETRAIN=enabled, RETRAIN_INTERVAL_DAYS=7
        )
        svc._running = False
        svc.initialize = _noop_initialize.__get__(svc, type(svc))
        svc.run_predictions = _noop_run_predictions.__get__(svc, type(svc))
        svc._launch_retrain = _noop_launch_retrain.__get__(svc, type(svc))
        try:
            svc.run_scheduled()
        except _StopLoop:
            pass
        return fake.jobs
    finally:
        main_mod.schedule = orig_schedule
        main_mod.time.sleep = orig_sleep


class RetrainFlagTest(unittest.TestCase):
    def test_flag_parsing(self):
        orig = os.environ.pop("ML_SERVICE_RETRAIN", None)
        try:
            self.assertFalse(_flag("ML_SERVICE_RETRAIN", "off"))
            for v in ("1", "on", "TRUE", "yes"):
                os.environ["ML_SERVICE_RETRAIN"] = v
                self.assertTrue(_flag("ML_SERVICE_RETRAIN", "off"), v)
            for v in ("0", "off", "false", ""):
                os.environ["ML_SERVICE_RETRAIN"] = v
                self.assertFalse(_flag("ML_SERVICE_RETRAIN", "off"), v)
        finally:
            os.environ.pop("ML_SERVICE_RETRAIN", None)
            if orig is not None:
                os.environ["ML_SERVICE_RETRAIN"] = orig

    def test_default_schedules_prediction_only(self):
        jobs = _run_with_flag(enabled=False)
        self.assertEqual(len(jobs), 1, [j[2] for j in jobs])
        self.assertIs(jobs[0][2].__func__, _noop_run_predictions)
        self.assertEqual(jobs[0][1], "19:00")

    def test_flag_on_restores_weekly_retrain(self):
        jobs = _run_with_flag(enabled=True)
        self.assertEqual(len(jobs), 2, [j[2] for j in jobs])
        self.assertIs(jobs[0][2].__func__, _noop_run_predictions)
        self.assertIs(jobs[1][2].__func__, _noop_launch_retrain)
        self.assertEqual(jobs[1][0], 7)


if __name__ == "__main__":
    unittest.main(verbosity=2)
