"""세션 간 파일 잠금 (advisory lock) — 터미널/게이트웨이/크론이 같은 파일을 동시에 쓰는 것을 막는다.

왜 필요한가: 2026-11-26 에 게이트웨이가 trader-agent/config_live.json 의 edge 값을 4→5 로 덮어썼다.
두 Hermes 세션과 다수 크론이 같은 저장소를 쓰므로, 쓰기 전에 명시적 잠금이 필요하다.

사용:
  acquire <name> [--owner discord] [--ttl 600] [--wait 0]
  release <name> [--owner discord]
  status [--json]
  run <name> -- <command...>        # 잠금 잡고 명령 실행 후 자동 해제

잠금 파일: <repo>/data/locks/<name>.lock (JSON: owner, pid, ts, ttl, note)
만료: ts + ttl 초과 시 stale 로 간주하고 회수한다(크래시 대비).
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timezone

LOG = logging.getLogger("session_lock")
PROJ = "/home/jhshi/analyist_dd"
LOCK_DIR = os.path.join(PROJ, "data", "locks")
DEFAULT_TTL = 600


def _path(name: str) -> str:
    safe = "".join(ch if ch.isalnum() or ch in "-_." else "_" for ch in name)
    return os.path.join(LOCK_DIR, f"{safe}.lock")


def _now() -> float:
    return time.time()


def _read(name: str) -> dict | None:
    path = _path(name)
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        LOG.warning("잠금 파일 읽기 실패 %s: %s — stale 로 처리", path, exc)
        return None


def _is_stale(lock: dict) -> bool:
    ttl = float(lock.get("ttl") or DEFAULT_TTL)
    return _now() - float(lock.get("ts") or 0) > ttl


def acquire(name: str, owner: str, ttl: int, wait: int, note: str = "") -> int:
    os.makedirs(LOCK_DIR, exist_ok=True)
    path = _path(name)
    deadline = _now() + max(0, wait)
    while True:
        lock = _read(name)
        if lock is None or _is_stale(lock):
            if lock is not None:
                LOG.warning("stale 잠금 회수: %s (owner=%s, %.0f초 경과)", name, lock.get("owner"), _now() - float(lock.get("ts") or 0))
            payload = {
                "name": name,
                "owner": owner,
                "pid": os.getpid(),
                "host": socket.gethostname(),
                "ts": _now(),
                "ttl": ttl,
                "note": note,
                "acquired_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            tmp = path + f".tmp{os.getpid()}"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(payload, f, ensure_ascii=False)
            os.replace(tmp, path)
            LOG.info("잠금 획득: %s (owner=%s, ttl=%ds)", name, owner, ttl)
            return 0
        if _now() >= deadline:
            LOG.error(
                "잠금 실패: %s 는 이미 %s 가 보유 중 (pid=%s, %.0f초 전, ttl=%s)",
                name, lock.get("owner"), lock.get("pid"), _now() - float(lock.get("ts") or 0), lock.get("ttl"),
            )
            return 2
        time.sleep(min(5.0, max(1.0, deadline - _now())))


def release(name: str, owner: str) -> int:
    path = _path(name)
    lock = _read(name)
    if lock is None:
        LOG.info("해제할 잠금 없음: %s", name)
        return 0
    if lock.get("owner") != owner:
        LOG.error("소유자 불일치: %s 는 %s 소유인데 %s 가 해제 시도", name, lock.get("owner"), owner)
        return 3
    os.remove(path)
    LOG.info("잠금 해제: %s (owner=%s)", name, owner)
    return 0


def status(as_json: bool) -> int:
    os.makedirs(LOCK_DIR, exist_ok=True)
    items = []
    for fn in sorted(os.listdir(LOCK_DIR)):
        if not fn.endswith(".lock"):
            continue
        name = fn[: -len(".lock")]
        lock = _read(name)
        if lock is None:
            continue
        items.append({**lock, "stale": _is_stale(lock), "age_s": round(_now() - float(lock.get("ts") or 0))})
    if as_json:
        print(json.dumps(items, ensure_ascii=False, indent=2))
        return 0
    if not items:
        print("  활성 잠금 없음")
        return 0
    for it in items:
        flag = "STALE" if it["stale"] else "HOLD"
        print(f"  [{flag}] {it['name']:32} owner={it.get('owner'):10} pid={it.get('pid'):6} {it['age_s']}초 전")
    return 0


def run_locked(name: str, owner: str, ttl: int, wait: int, cmd: list[str]) -> int:
    rc = acquire(name, owner, ttl, wait, note=" ".join(cmd)[:200])
    if rc != 0:
        return rc
    try:
        return subprocess.call(cmd)
    finally:
        release(name, owner)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    argv = sys.argv[1:]
    if argv and argv[0] == "run":
        if "--" not in argv:
            LOG.error("run 모드는 '--' 뒤에 실행할 명령이 필요합니다: run <name> [opts] -- <cmd...>")
            return 1
        cut = argv.index("--")
        head, cmd = argv[1:cut], argv[cut + 1 :]
        if not cmd:
            LOG.error("run 에 실행할 명령이 없습니다")
            return 1
        p_head = argparse.ArgumentParser(prog="session_lock run")
        p_head.add_argument("name")
        p_head.add_argument("--owner", default="discord")
        p_head.add_argument("--ttl", type=int, default=DEFAULT_TTL)
        p_head.add_argument("--wait", type=int, default=0)
        h = p_head.parse_args(head)
        return run_locked(h.name, h.owner, h.ttl, h.wait, cmd)

    ap = argparse.ArgumentParser(prog="session_lock")
    sub = ap.add_subparsers(dest="action", required=True)

    p_acq = sub.add_parser("acquire")
    p_acq.add_argument("name")
    p_acq.add_argument("--owner", default="discord")
    p_acq.add_argument("--ttl", type=int, default=DEFAULT_TTL)
    p_acq.add_argument("--wait", type=int, default=0)

    p_rel = sub.add_parser("release")
    p_rel.add_argument("name")
    p_rel.add_argument("--owner", default="discord")

    p_st = sub.add_parser("status")
    p_st.add_argument("--json", action="store_true")

    args = ap.parse_args(argv)
    if args.action == "acquire":
        return acquire(args.name, args.owner, args.ttl, args.wait)
    if args.action == "release":
        return release(args.name, args.owner)
    return status(args.json)


if __name__ == "__main__":
    raise SystemExit(main())
