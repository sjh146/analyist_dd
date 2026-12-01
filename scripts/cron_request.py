"""크론 변경 요청 큐 — crontab 편집은 터미널 세션 단독, 게이트웨이는 요청만 남긴다.

WHY(2026-12-01): 두 세션이 `crontab -l > tmp; crontab tmp` 를 각자 하면 **나중에 쓴 쪽이
상대 변경을 통째로 덮어쓴다**(병합 개념이 없다). 그래서 쓰기 권한을 한쪽으로 모으고,
다른 쪽은 큐에 요청만 적재한다. 터미널 세션이 주기적으로 큐를 비우며 반영한다.

사용:
    python3 scripts/cron_request.py add --schedule "30 7 * * 1-5" \
        --command "/home/jhshi/cron/foo.sh" --why "수집 누락 보완" --owner discord
    python3 scripts/cron_request.py list
    python3 scripts/cron_request.py done CRQ000012 --note "반영(schedule 유지)"
    python3 scripts/cron_request.py reject CRQ000012 --note "중복"
"""
from __future__ import annotations

import argparse
import json
import os
import tempfile
from datetime import datetime, timedelta, timezone

KST = timezone(timedelta(hours=9))
PATH = "/home/jhshi/analyist_dd/data/state/cron_requests.json"
LIVE_PATH = "/home/jhshi/analyist_dd/data/state/crontab_live.txt"


def _load() -> dict:
    if not os.path.exists(PATH):
        return {"seq": 0, "items": [], "crontab_snapshot": ""}
    with open(PATH, encoding="utf-8") as fh:
        return json.load(fh)


def _save(data: dict) -> None:
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(PATH), suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
    os.replace(tmp, PATH)


def add(schedule: str, command: str, why: str, owner: str) -> str:
    data = _load()
    data["seq"] += 1
    rid = f"CRQ{data['seq']:06d}"
    data["items"].append({
        "id": rid, "owner": owner, "schedule": schedule, "command": command,
        "why": why, "status": "pending",
        "created": datetime.now(KST).isoformat(timespec="seconds"),
    })
    _save(data)
    return rid


def set_status(rid: str, status: str, note: str = "") -> bool:
    data = _load()
    for it in data["items"]:
        if it["id"] == rid:
            it["status"] = status
            it["note"] = note
            it["closed"] = datetime.now(KST).isoformat(timespec="seconds")
            _save(data)
            return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("add")
    a.add_argument("--schedule", required=True)
    a.add_argument("--command", required=True)
    a.add_argument("--why", default="")
    a.add_argument("--owner", default="gateway")
    sub.add_parser("list")
    for name in ("done", "reject"):
        c = sub.add_parser(name)
        c.add_argument("id")
        c.add_argument("--note", default="")
    args = ap.parse_args()

    if args.cmd == "add":
        print(add(args.schedule, args.command, args.why, args.owner))
        return 0
    if args.cmd == "list":
        data = _load()
        pend = [i for i in data["items"] if i["status"] == "pending"]
        print(f"대기 {len(pend)}건 / 전체 {len(data['items'])}건")
        for it in pend:
            print(f"  {it['id']} [{it['owner']}] {it['schedule']}  {it['command'][:70]}")
            if it["why"]:
                print(f"      사유: {it['why'][:100]}")
        return 0
    return 0 if set_status(args.id, "done" if args.cmd == "done" else "rejected",
                           args.note) else 1


if __name__ == "__main__":
    raise SystemExit(main())
