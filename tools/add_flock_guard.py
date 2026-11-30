#!/usr/bin/env python3
"""크론 스크립트에 중복 실행 방지(flock) 헤더를 삽입한다.

WHY(2026-11-30): 수집·파이프라인이 느려지면 다음 회차와 겹쳐 같은 작업이 두 번 돈다
(브리지 요청 2배, 피드 이중 발행, DB 잠금 경합). 이미 실행 중이면 이번 회차를 건너뛴다.

사용:
    python3 tools/add_flock_guard.py --dry-run
    python3 tools/add_flock_guard.py
"""
from __future__ import annotations

import argparse
import pathlib

TARGETS = [
    "/home/jhshi/analyist_dd/cron/daytrading_pipeline.sh",
    "/home/jhshi/analyist_dd/cron/daytrading_feed_intraday.sh",
    "/home/jhshi/cron/daytrading_feed.sh",
    "/home/jhshi/cron/feed_publish.sh",
    "/home/jhshi/cron/evening_pipeline.sh",
    "/home/jhshi/cron/kis_minute.sh",
    "/home/jhshi/cron/swing_pipeline.sh",
    "/home/jhshi/cron/supply_features.sh",
]

GUARD = '''
# --- 중복 실행 방지 (2026-11-30) -------------------------------------- #
# 이전 실행이 끝나지 않았으면 이번 회차는 건너뛴다(요청 중복·DB 잠금 경합 방지).
exec 9>"/tmp/cronguard_$(basename "$0").lock"
flock -n 9 || { echo "[skip $(date '+%F %T')] 이전 실행이 아직 진행 중"; exit 0; }
# ---------------------------------------------------------------------- #
'''


def patch(path: str, dry_run: bool) -> str:
    p = pathlib.Path(path)
    if not p.exists():
        return "없음"
    text = p.read_text(encoding="utf-8")
    if "cronguard_" in text:
        return "이미 적용"
    lines = text.splitlines(keepends=True)
    if not lines or not lines[0].startswith("#!"):
        return "shebang 없음 — 건너뜀"
    new = lines[0] + GUARD + "".join(lines[1:])
    if not dry_run:
        p.write_text(new, encoding="utf-8")
    return "적용" if not dry_run else "적용(예정)"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    for t in TARGETS:
        print(f"{patch(t, args.dry_run):<10} {t}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
