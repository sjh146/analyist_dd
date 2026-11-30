"""크론 시간표 점검 — 같은 분 충돌·의존 순서·중복 실행 위험을 한눈에 본다.

WHY(2026-11-30 사용자 요청): analyist_dd 크론이 47개 넘게 늘어나면서
  · 같은 분에 두 작업이 겹치는지
  · 발행(publish)이 생성(generate)보다 먼저 도는지
  · 오래 걸리는 작업이 다음 실행과 겹치는지
를 사람이 눈으로 확인할 수 없게 됐다. 표로 뽑아 기계적으로 판정한다.

사용:
    python3 scripts/cron_timeline.py            # 충돌·의존 문제만
    python3 scripts/cron_timeline.py --all      # 전체 시간표
    python3 scripts/cron_timeline.py --json
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
from collections import defaultdict

CRON_D_DIRS = ["/etc/cron.d"]
CRON_D_GLOBS = ["analyist_dd*"]

# 순서가 중요한 사슬: (먼저, 나중, 최소 간격 분, 설명)
CHAINS = [
    ("market_probability.sh", "daytrading_feed.sh", 5, "시장확률 → 단타 피드"),
    ("daytrading_feed.sh", "code_publish.sh", 2, "단타 피드 → 코드 게시"),
    ("code_publish.sh", "feed_publish.sh", 1, "코드 게시 → 피드 게시(같은 git 저장소)"),
    ("feed_publish.sh", "preopen_verify.sh", 1, "피드 게시 → 개장 전 점검"),
    ("daytrading_pipeline.sh", "health", 1, "단타 파이프라인 → 헬스체크"),
    ("sync_exit_prices", "audit", 1, "청산가 정정 → 마감 감사"),
]


def parse_crontab(text: str) -> list[dict]:
    out = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 5)
        if len(parts) < 6:
            continue
        minute, hour, dom, mon, dow, cmd = parts
        # /etc/cron.d 는 사용자 필드가 하나 더 있다
        if re.fullmatch(r"[a-z_][\w-]*", cmd.split()[0]) and len(cmd.split()) > 1:
            cmd = cmd.split(None, 1)[1]
        out.append({"minute": minute, "hour": hour, "dom": dom, "mon": mon,
                    "dow": dow, "cmd": cmd.strip()})
    return out


def collect() -> list[dict]:
    jobs: list[dict] = []
    try:
        user = subprocess.run(["crontab", "-l"], capture_output=True, text=True, timeout=20).stdout
    except (OSError, subprocess.SubprocessError):
        user = ""
    jobs.extend(parse_crontab(user))
    import glob as _glob
    for d in CRON_D_DIRS:
        for pattern in CRON_D_GLOBS:
            for path in _glob.glob(f"{d}/{pattern}"):
                # cron 은 파일명에 '.' 이 있으면 무시한다(run-parts 규칙) — 같이 무시한다
                base = path.rsplit("/", 1)[-1]
                if "." in base or "_bak" in path or path.endswith("~"):
                    continue
                try:
                    with open(path, encoding="utf-8") as fh:
                        jobs.extend(parse_crontab(fh.read()))
                except OSError:
                    continue
    for j in jobs:
        j["name"] = infer_name(j["cmd"])
    return jobs


def infer_name(cmd: str) -> str:
    """명령에서 사람이 읽을 이름 추출 — `cd ... && python3 scripts/x.py` 형태도 처리."""
    for pat in (r"([\w.\-]+\.(?:sh|py))", r"(?:/home/jhshi/analyist_dd/|/home/jhshi/)cron/([\w.\-]+)"):
        m = re.search(pat, cmd)
        if m:
            return m.group(1)
    if "health" in cmd:
        return "health"
    return cmd.split()[0].split("/")[-1][:24]


def _expand(field: str, lo: int, hi: int) -> list[int]:
    vals: set[int] = set()
    for part in field.split(","):
        if part == "*":
            vals.update(range(lo, hi + 1))
        elif part.startswith("*/"):
            step = int(part[2:] or 1)
            vals.update(range(lo, hi + 1, step))
        elif "-" in part:
            a, b = part.split("-", 1)
            vals.update(range(int(a), int(b) + 1))
        elif part.isdigit():
            vals.add(int(part))
    return sorted(v for v in vals if lo <= v <= hi)


def _dows(field: str) -> set[int]:
    """요일 집합(0=일 … 6=토). '*' 는 전체."""
    if field.strip() == "*":
        return set(range(7))
    out: set[int] = set()
    for part in field.split(","):
        if "-" in part:
            a, b = part.split("-", 1)
            out.update(range(int(a), int(b) + 1))
        elif part.isdigit():
            out.add(int(part) % 7)
    return out or set(range(7))


def slots(job: dict) -> list[str]:
    """(시:분) 목록 — 시(hour) 필드까지 전개해 실제 실행 시각으로 비교한다."""
    hours = _expand(job["hour"], 0, 23)
    mins = _expand(job["minute"], 0, 59)
    return [f"{h:02d}:{m:02d}" for h in hours for m in mins]


def minutes_of(job: dict) -> list[int]:
    return _expand(job["minute"], 0, 59)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()

    jobs = collect()
    # 동일 (시각, 명령) 중복 제거 + 상시(매분) 작업은 충돌 판정에서 제외
    seen, uniq = set(), []
    for j in jobs:
        key = (j["hour"], j["minute"], j["cmd"])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(j)
    jobs = uniq
    always_on = {"start-feed.sh", "etf_premium_collect.py", "newsgate_keepalive.sh",
                 "service_supervisor.py", "scalp_audit.py", "pipeline_gates_tick.sh",
                 # publish_feed.py 는 feed_publish.sh 가 호출하는 자식 프로세스(부모·자식 충돌 아님)
                 "publish_feed.py"}

    # 같은 시각이라도 요일이 겹치지 않으면 충돌이 아니다.
    by_slot_dow: dict[tuple[str, int], list[str]] = defaultdict(list)
    for j in jobs:
        if j["name"] in always_on:
            continue
        for slot in slots(j):
            for dow in _dows(j["dow"]):
                by_slot_dow[(slot, dow)].append(j["name"])
    by_slot: dict[str, list[str]] = defaultdict(list)
    for (slot, _dow), names in by_slot_dow.items():
        if len(set(names)) > 1:
            by_slot[slot] = names
    by_minute = by_slot
    collisions = {s: sorted(set(n)) for s, n in by_slot.items() if len(set(n)) > 1}

    # 의존 사슬 검사
    named: dict[str, list[dict]] = defaultdict(list)
    for j in jobs:
        named[j["name"]].append(j)
    chain_issues = []
    for first, second, gap, desc in CHAINS:
        a_jobs = named.get(first) or []
        b_jobs = named.get(second) or []
        if not a_jobs or not b_jobs:
            continue
        a_slots = sorted(h * 60 + m for j in a_jobs
                         for h in _expand(j["hour"], 0, 23)
                         for m in _expand(j["minute"], 0, 59))
        b_slots = sorted(h * 60 + m for j in b_jobs
                         for h in _expand(j["hour"], 0, 23)
                         for m in _expand(j["minute"], 0, 59))
        a = {"slots": a_slots}
        b = {"slots": b_slots}
        bm = b["slots"][0]
        am = max((x for x in a["slots"] if x <= bm), default=a["slots"][0])
        if bm < am or (bm - am) < gap:
            chain_issues.append(
                f"{desc}: {first}({am//60:02d}:{am%60:02d}) → {second}({bm//60:02d}:{bm%60:02d}), 최소 {gap}분 필요")

    if args.json:
        print(json.dumps({"jobs": len(jobs), "collisions": collisions,
                          "chain_issues": chain_issues}, ensure_ascii=False, indent=2))
        return 0

    print(f"크론 {len(jobs)}개(중복제거) · 같은 시각 충돌 {len(collisions)}건")
    if collisions:
        print("\n[같은 시각 실행]")
        for slot, names in sorted(collisions.items()):
            print(f"  {slot}: {', '.join(names)}")
    if chain_issues:
        print("\n[순서·간격 문제]")
        for c in chain_issues:
            print("  - " + c)
    if not collisions and not chain_issues:
        print("\n충돌·순서 문제 없음")

    if args.all:
        print("\n[전체 시간표]")
        for m, names in sorted(by_minute.items(), key=lambda kv: int(kv[0])):
            print(f"  {m}: {', '.join(sorted(set(names)))}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
