#!/usr/bin/env python3
"""자기비교 가드 회귀 테스트 — fillable_topk_expectancy.py.

왜: 2026-12-05 CG674 가 '같은-풀 엣지'를 재려고 --arm-jsonl == --control-jsonl(같은 태그)로 돌렸고,
도구가 막지 않아 paired Δ 가 전 세션 ties(0)인 퇴화 요약을 정상 출력했다. 의도된 같은-풀 측정은
--same-pool 로만 허용한다. 이 테스트는 그 가드가 다시 느슨해지지 않게 잠근다.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOL = ROOT / "scripts" / "fillable_topk_expectancy.py"


def _dump(path: Path, tag: str) -> None:
    rows = [
        {"exp": tag, "fold": 1, "date": "2026-01-02", "code": "000001",
         "y_true": 1, "y_pred": 0.6, "fwd_ret": 0.01},
        {"exp": tag, "fold": 1, "date": "2026-01-02", "code": "000002",
         "y_true": 0, "y_pred": 0.4, "fwd_ret": -0.01},
    ]
    with path.open("w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


def case_same_file_same_tag(tmp: Path) -> tuple[bool, str]:
    p = tmp / "d.jsonl"
    _dump(p, "t")
    cp = subprocess.run(
        [sys.executable, str(TOOL), "--arm-jsonl", str(p), "--arm-tag", "t",
         "--control-jsonl", str(p), "--control-tag", "t", "--k", "1"],
        capture_output=True, text=True, timeout=120,
    )
    ok = cp.returncode == 2 and "같은 파일·같은 태그" in cp.stderr
    return ok, f"rc={cp.returncode} stderr={cp.stderr.strip()[:120]}"


def case_same_pool_allowed(tmp: Path) -> tuple[bool, str]:
    """--same-pool 이면 가드가 열려야 한다(이후 단계 실패는 이 테스트 범위 밖 — rc 2 메시지로 구분)."""
    p = tmp / "d.jsonl"
    _dump(p, "t")
    cp = subprocess.run(
        [sys.executable, str(TOOL), "--arm-jsonl", str(p), "--arm-tag", "t",
         "--control-jsonl", str(p), "--control-tag", "t", "--same-pool", "--k", "1"],
        capture_output=True, text=True, timeout=180,
    )
    guard_hit = "같은 파일·같은 태그" in cp.stderr
    return (not guard_hit), f"rc={cp.returncode} guard_hit={guard_hit}"


def main() -> int:
    fails = 0
    with tempfile.TemporaryDirectory() as td:
        tmp = Path(td)
        for name, fn in (("자기비교 가드 rc=2", case_same_file_same_tag),
                         ("--same-pool 이면 통과", case_same_pool_allowed)):
            try:
                ok, detail = fn(tmp)
            except Exception as e:  # noqa: BLE001
                ok, detail = False, f"예외 {e!r}"
            print(f"[{'PASS' if ok else 'FAIL'}] {name} — {detail}")
            fails += 0 if ok else 1
    print("ALL PASS" if fails == 0 else f"{fails} FAIL")
    return 1 if fails else 0


if __name__ == "__main__":
    raise SystemExit(main())
