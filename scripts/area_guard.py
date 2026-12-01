"""영역 판정·커밋 가드 — 두 세션(터미널·디스코드)과 크론이 같은 저장소를 쓸 때 충돌을 막는다.

WHY(2026-12-01 사용자 요청): 게이트웨이가 analyist_dd 작업을 계속 커밋하고, 터미널 세션은
라이브 경로·크론·배포를 만진다. 규약 문서(docs/SESSION_COLLAB.md)만으로는 지켜지지 않았고
11-26 에 게이트웨이가 config_live.json 을 덮어썼다. 그래서 **경로 → 영역 → 소유자** 를
기계적으로 판정하고, 커밋 직전에 잠금과 소유권을 검사한다.

영역:
  A  터미널 전속 (라이브 트레이더·크론·배포)   — 게이트웨이는 읽기만
  B  게이트웨이 전속 (백로그·엔지니어 루프·리포트)
  C  공유 (문서·공용 스크립트·모델 파일)        — session_lock 필요
  D  자유 (data/ 산출물·로그·캐시)

사용:
    python3 scripts/area_guard.py areas
    python3 scripts/area_guard.py check --owner terminal $(git diff --cached --name-only)
    python3 scripts/area_guard.py check --owner discord --strict
종료코드: 0 통과, 2 위반(차단), 1 사용오류
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys

PROJ = "/home/jhshi/analyist_dd"
LOCK_DIR = os.path.join(PROJ, "data", "locks")

# (접두사, 영역) — 위에서부터 먼저 맞는 규칙이 적용된다
RULES: list[tuple[str, str]] = [
    # A: 터미널 전속
    ("cron/", "A"),
    ("deploy/", "A"),
    ("scripts/code_publish_auto.py", "A"),
    ("scripts/feed_export.py", "A"),
    ("scripts/publish_code_github.py", "A"),
    ("scripts/daytrading_pipeline.sh", "A"),
    ("scripts/preopen_verify", "A"),
    ("scripts/api_health_probe.py", "A"),
    ("scripts/cron_timeline.py", "A"),
    ("tools/add_flock_guard.py", "A"),
    ("tools/commit_guard", "A"),
    # B: 게이트웨이 전속
    ("docs/QUANT_MODEL_BACKLOG.json", "B"),
    ("docs/QUANT_TRADER_BACKLOG.json", "B"),
    ("docs/QUANT_RESEARCH_BACKLOG.json", "B"),
    ("docs/QUANT_BOARD.md", "B"),
    ("docs/QUANT_FINDINGS.md", "B"),
    ("docs/SCOREBOARD.md", "B"),
    ("scripts/model_engineer_cycle.py", "B"),
    ("scripts/ask_inbox.py", "B"),
    ("scripts/session_lock.py", "B"),
    # C: 공유 — 잠금 필수
    ("scripts/", "C"),
    ("docs/", "C"),
    ("services/", "C"),
    ("tests/", "C"),
    # D: 자유
    ("data/", "D"),
]

# 잠금 이름 규칙: 공유 영역 커밋은 이 이름들 중 하나로 잠그고 한다
LOCK_HINTS = {
    "docs/": "quant_docs",
    "scripts/": "quant_scripts",
    "services/": "model_files",
}


def area_of(path: str) -> str:
    p = path.lstrip("./")
    for prefix, area in RULES:
        if p == prefix or p.startswith(prefix):
            return area
    return "C"


def owner_of(area: str) -> str:
    return {"A": "terminal", "B": "gateway", "C": "shared", "D": "any"}[area]


def active_locks() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not os.path.isdir(LOCK_DIR):
        return out
    now = __import__("time").time()
    for name in os.listdir(LOCK_DIR):
        if not name.endswith(".lock"):
            continue
        fp = os.path.join(LOCK_DIR, name)
        try:
            with open(fp, encoding="utf-8") as fh:
                info = json.load(fh)
        except (OSError, ValueError):
            continue
        if now > float(info.get("ts", 0)) + float(info.get("ttl", 600)):
            continue  # stale
        out[name[:-5]] = info
    return out


def check(paths: list[str], owner: str, strict: bool, force: bool = False) -> int:
    locks = active_locks()
    violations: list[str] = []
    warnings: list[str] = []

    for p in paths:
        area = area_of(p)
        a_owner = owner_of(area)
        if area == "D":
            continue
        if a_owner != "shared" and a_owner != owner:
            violations.append(f"[{area}] {p} — {a_owner} 전속 (커밋 주체: {owner})")
            continue
        if area == "C":
            hint = next((v for k, v in LOCK_HINTS.items() if p.startswith(k)), "quant_shared")
            held = locks.get(hint)
            if held and held.get("owner") != owner:
                violations.append(f"[C] {p} — '{hint}' 잠금 보유자 {held.get('owner')}")
            elif not held:
                warnings.append(f"[C] {p} — '{hint}' 잠금 없이 커밋 (session_lock.py run {hint} -- ...)")

    for v in violations:
        print(f"위반 {v}", file=sys.stderr)
    for w in warnings:
        print(f"경고 {w}", file=sys.stderr)

    if violations and force:
        for v in violations:
            print(f"강제통과 {v}", file=sys.stderr)
        print("\n경고: AREA_GUARD_FORCE 로 영역 위반을 통과시켰습니다. "
              "커밋 메시지에 사유를 적고, 사용자 승인 없는 A영역 변경은 금지입니다.", file=sys.stderr)
        return 0
    if violations:
        print("\n커밋 중단: 영역 소유권 위반입니다. "
              "docs/SESSION_COLLAB.md 의 분업표를 확인하세요.", file=sys.stderr)
        return 2
    if warnings and strict:
        print("\n커밋 중단(--strict): 공유 영역은 잠금 안에서 커밋해야 합니다.", file=sys.stderr)
        return 2
    return 0


def staged_files() -> list[str]:
    res = subprocess.run(["git", "-C", PROJ, "diff", "--cached", "--name-only"],
                         capture_output=True, text=True, check=False)
    return [ln for ln in res.stdout.splitlines() if ln.strip()]


def cmd_areas() -> int:
    print(f"{'영역':<4}{'소유자':<10}경로 규칙")
    for prefix, area in RULES:
        print(f"{area:<4}{owner_of(area):<10}{prefix}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("areas")
    pchk = sub.add_parser("check")
    pchk.add_argument("--owner", default="terminal", choices=["terminal", "gateway", "cron"])
    pchk.add_argument("--strict", action="store_true")
    pchk.add_argument("--force", action="store_true",
                      help="영역 위반을 경고로 낮춘다(사유를 커밋 메시지에 남길 것)")
    pchk.add_argument("paths", nargs="*")
    args = ap.parse_args()

    if args.cmd == "areas":
        return cmd_areas()
    paths = args.paths or staged_files()
    if not paths:
        return 0
    if args.force or os.environ.get("AREA_GUARD_FORCE") == "1":
        args.force = True
    return check(paths, args.owner, args.strict, args.force)


if __name__ == "__main__":
    raise SystemExit(main())
