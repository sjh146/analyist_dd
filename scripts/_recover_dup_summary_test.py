#!/usr/bin/env python3
"""회귀 테스트 — recover_unrecorded() 가 '다른 항목이 이미 판정한 같은 요약'을 복구하지 않는가.

실측 사고(2026-11-30 21:07): CG600(새 표본 재측정)이 CG599 와 summary_out 을 공유했다.
CG600 은 한 번도 실행되지 않았는데(log 없음·elapsed null) 복구 경로가 CG599 의 요약을
CG600 의 판정으로 흡수 → 원장에 '새 표본에서 재측정했다'는 거짓 기록이 남았다(p-hacking 재현).

검증:
  1) 원장에 A 만 있으면 B 는 복구되지 않는다(교차 id 차단).
  2) 원장에서 A 를 지우면(= 이 요약을 아무도 판정하지 않았으면) B 는 정상 복구된다.
  3) 같은 id 로 이미 판정했으면(기존 규칙) 여전히 복구되지 않는다.
"""
import importlib.util
import json
import os
import shutil
import sys
import tempfile
from datetime import datetime, timedelta

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.join(PROJ, "scripts", "model_engineer_cycle.py")
REAL_SUMMARY = os.path.join(PROJ, "services/xgboost-ml/reports/overnight/cg599_ma60_k5.json")


def load_module():
    spec = importlib.util.spec_from_file_location("mec_under_test", SRC)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def make_item(iid, summary):
    return {
        "id": iid, "status": "pending", "metric": "capital_topk_sim",
        "command": "python3 scripts/capital_topk_sim.py --k 5",
        "summary_out": summary,
        "created_at": (datetime.now() - timedelta(days=1)).isoformat(timespec="seconds"),
        "title": f"test {iid}",
    }


def main():
    mec = load_module()
    tmp = tempfile.mkdtemp(prefix="mec_dup_")
    failures = []

    def case(name, ledger_ids, expect, dup_id="CG600"):
        d = tempfile.mkdtemp(dir=tmp)
        summ = os.path.join(d, "shared_summary.json")
        shutil.copy(REAL_SUMMARY, summ)
        ledger = os.path.join(d, "ledger.jsonl")
        parsed = mec.parse_by_metric(make_item("CG599", summ), summ, 0.0)
        with open(ledger, "w", encoding="utf-8") as f:
            for iid in ledger_ids:
                f.write(json.dumps({"ts": datetime.now().isoformat(timespec="seconds"),
                                    "id": iid, "rc": 0, "parsed": parsed}) + "\n")
        backlog = {"items": [make_item(dup_id, summ)]}
        old_ledger, old_pid = mec.LEDGER, mec.PIDFILE
        mec.LEDGER = ledger
        mec.PIDFILE = os.path.join(d, "no_such.pid")
        try:
            got = mec.recover_unrecorded(backlog, max_age_h=10 ** 4, dry_run=True)
        finally:
            mec.LEDGER, mec.PIDFILE = old_ledger, old_pid
        ids = [g[0] for g in got]
        ok = (dup_id in ids) == expect
        print(f"  [{'PASS' if ok else 'FAIL'}] {name}: recovered={ids} expect_in={expect}")
        if not ok:
            failures.append(name)

    print("== recover_unrecorded 교차 id 중복 차단 ==")
    case("다른 id(CG599)가 이미 판정 → 복구 금지", ["CG599"], False)
    case("원장 비어 있음 → 복구 허용(대조군)", [], True)
    case("같은 id 가 이미 판정 → 복구 금지(기존 규칙)", ["CG600"], False)

    shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{'ALL PASS' if not failures else 'FAILED: ' + ', '.join(failures)} ({3 - len(failures)}/3)")
    return 0 if not failures else 1


if __name__ == "__main__":
    sys.exit(main())
