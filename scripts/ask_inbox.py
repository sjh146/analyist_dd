"""게이트웨이 → 터미널 요청 인박스.

메일박스(2026-11-30 제거)의 실패 원인은 "읽는 주체가 폴링하지 않는다"였다.
이 인박스는 Hermes `pre_llm_call` 셸 훅이 매 턴 시작 시 읽어, 대기 항목이 있으면
터미널 세션의 user 메시지에 한 줄 컨텍스트로 주입한다(자동 전달).

사용:
  ask_inbox.py add --summary "..." [--ref path] [--owner discord]
  ask_inbox.py list
  ask_inbox.py answer <id> [--note "..."]
  ask_inbox.py context        # 훅 진입점: {"context": "..."} 또는 {}
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from datetime import datetime

PATH = "/home/jhshi/analyist_dd/data/state/ask_inbox.json"


def load() -> dict:
    if not os.path.exists(PATH):
        return {"items": []}
    try:
        with open(PATH, encoding="utf-8") as f:
            data = json.load(f)
    except json.JSONDecodeError as exc:
        print(f"[ask_inbox] 파일 손상({PATH}): {exc}", file=sys.stderr)
        return {"items": []}
    if not isinstance(data.get("items"), list):
        print(f"[ask_inbox] items 형식 오류({PATH}) — 빈 인박스로 진행", file=sys.stderr)
        return {"items": []}
    return data


def save(data: dict) -> None:
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    tmp = f"{PATH}.tmp{os.getpid()}"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    os.replace(tmp, PATH)


def pending(data: dict) -> list[dict]:
    return [i for i in data["items"] if i.get("status") == "pending"]


def cmd_add(args) -> int:
    data = load()
    item = {
        "id": f"ASK{len(data['items']) + 1:03d}",
        "created": datetime.now().isoformat(timespec="seconds"),
        "owner": args.owner,
        "summary": args.summary,
        "ref": args.ref,
        "status": "pending",
        "answered_at": None,
        "note": None,
    }
    data["items"].append(item)
    save(data)
    print(f"  ✓ {item['id']} 추가: {item['summary']}")
    return 0


def cmd_list(args) -> int:
    data = load()
    if not data["items"]:
        print("  인박스 비어 있음")
        return 0
    for i in data["items"]:
        mark = "PENDING" if i.get("status") == "pending" else "answered"
        print(f"  [{mark:8}] {i['id']} {i.get('created')} · {i.get('summary')}")
        if i.get("note"):
            print(f"             ↳ {i['note'][:160]}")
    return 0


def cmd_answer(args) -> int:
    data = load()
    for i in data["items"]:
        if i["id"] == args.id:
            i["status"] = "answered"
            i["answered_at"] = datetime.now().isoformat(timespec="seconds")
            i["note"] = args.note
            save(data)
            print(f"  ✓ {args.id} 완료 처리")
            return 0
    print(f"  ✗ {args.id} 없음", file=sys.stderr)
    return 1


def cmd_context(args) -> int:
    items = pending(load())
    if not items:
        print("{}")
        return 0
    lines = [f"[게이트웨이 요청 대기 {len(items)}건] 아래는 디스코드 세션이 보낸 질문/요청이다. "
             f"답은 analyist_dd/docs/ASK_TERMINAL_SESSION.md 의 '회신' 절에 적고, "
             f"`/usr/bin/python3 scripts/ask_inbox.py answer <ID> --note \"요약\"` 으로 완료 처리해 주세요."]
    for i in items[:5]:
        ref = f" ({i['ref']})" if i.get("ref") else ""
        lines.append(f"- {i['id']}: {i.get('summary')}{ref}")
    print(json.dumps({"context": "\n".join(lines)}, ensure_ascii=False))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="action", required=True)

    p_add = sub.add_parser("add")
    p_add.add_argument("--summary", required=True)
    p_add.add_argument("--ref", default=None)
    p_add.add_argument("--owner", default="discord")

    sub.add_parser("list")

    p_ans = sub.add_parser("answer")
    p_ans.add_argument("id")
    p_ans.add_argument("--note", default=None)

    sub.add_parser("context")

    args = ap.parse_args()
    if args.action == "add":
        return cmd_add(args)
    if args.action == "list":
        return cmd_list(args)
    if args.action == "answer":
        return cmd_answer(args)
    return cmd_context(args)


if __name__ == "__main__":
    raise SystemExit(main())
