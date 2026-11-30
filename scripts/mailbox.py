"""터미널 세션 ↔ 디스코드 게이트웨이 세션 메일박스.

WHY: 두 세션은 같은 머신의 다른 Hermes 세션이라 서로의 대화를 볼 수 없다(세션 격리).
     공유 파일이 유일하게 확실한 양방향 채널이다. 터미널→디스코드는 `hermes send`로
     즉시 보낼 수 있지만, 디스코드→터미널은 세션이 파일에 써야 읽을 수 있다.

구조:
    ~/.hermes/mailbox/to_discord.jsonl   터미널이 쓰고, flush 가 hermes send 로 전달
    ~/.hermes/mailbox/to_terminal.jsonl  디스코드 세션이 쓰고, 터미널이 읽고 ack
    ~/.hermes/mailbox/sent/               전달 완료분 이동

사용:
    python3 scripts/mailbox.py post "내용"          # 터미널 → 디스코드 (즉시 전송)
    python3 scripts/mailbox.py post "내용" --queue  # 큐에만 넣기(크론이 전송)
    python3 scripts/mailbox.py read                 # 디스코드 → 터미널 새 메시지
    python3 scripts/mailbox.py ack                   # 읽은 것 ack 처리
    python3 scripts/mailbox.py flush                 # 큐 → 디스코드 전송(크론용)
    python3 scripts/mailbox.py status
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path(os.environ.get("HERMES_MAILBOX", Path.home() / ".hermes" / "mailbox"))
TO_DISCORD = BASE / "to_discord.jsonl"
TO_TERMINAL = BASE / "to_terminal.jsonl"
SENT = BASE / "sent"
TARGET = os.environ.get("MAILBOX_DISCORD_TARGET", "discord:#bc250")


def _ensure() -> None:
    BASE.mkdir(parents=True, exist_ok=True)
    SENT.mkdir(parents=True, exist_ok=True)
    for f in (TO_DISCORD, TO_TERMINAL):
        f.touch(exist_ok=True)


def _append(path: Path, text: str, meta: dict | None = None) -> dict:
    entry = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "from": (meta or {}).get("from", "terminal"),
             "text": text}
    if meta and "sent" in meta:
        entry["sent"] = meta["sent"]
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return entry


def _read_all(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    return out


def _send(text: str) -> tuple[bool, str]:
    try:
        r = subprocess.run(["hermes", "send", "-t", TARGET, text],
                           capture_output=True, text=True, timeout=90)
        ok = r.returncode == 0
        return ok, (r.stdout or r.stderr or "").strip()[-300:]
    except (subprocess.TimeoutExpired, OSError) as exc:
        return False, str(exc)


def cmd_post(args) -> int:
    _ensure()
    if args.queue:
        _append(TO_DISCORD, args.text)
        print("queued")
        return 0
    ok, msg = _send(args.text)
    _append(TO_DISCORD, args.text, {"from": "terminal", "sent": ok})
    print(("sent" if ok else "send failed: " + msg))
    return 0 if ok else 1


def cmd_read(args) -> int:
    _ensure()
    msgs = [m for m in _read_all(TO_TERMINAL) if not m.get("acked")]
    if not msgs:
        print("새 메시지 없음")
        return 0
    for m in msgs:
        print(f"[{m['ts']}] {m.get('from','discord')}: {m['text']}")
    return 0


def cmd_ack(args) -> int:
    _ensure()
    msgs = _read_all(TO_TERMINAL)
    if not msgs:
        print("ack 대상 없음")
        return 0
    for m in msgs:
        m["acked"] = True
    tmp = TO_TERMINAL.with_suffix(".tmp")
    tmp.write_text("\n".join(json.dumps(m, ensure_ascii=False) for m in msgs) + "\n", encoding="utf-8")
    tmp.replace(TO_TERMINAL)
    print(f"acked {len(msgs)}건")
    return 0


def cmd_flush(args) -> int:
    _ensure()
    queued = [m for m in _read_all(TO_DISCORD) if not m.get("sent")]
    if not queued:
        print("")
        return 0
    payload = "\n".join(m["text"] for m in queued)
    ok, msg = _send(payload)
    if not ok:
        print(f"flush 실패: {msg}")
        return 1
    stamp = time.strftime("%Y%m%d_%H%M%S")
    for m in queued:
        m["sent"] = True
        with open(SENT / f"{stamp}.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(m, ensure_ascii=False) + "\n")
    TO_DISCORD.write_text("", encoding="utf-8")
    print(f"flushed {len(queued)}건")
    return 0


def cmd_status(args) -> int:
    _ensure()
    print(f"mailbox {BASE}")
    print(f"  to_discord  {len(_read_all(TO_DISCORD))}건 대기")
    print(f"  to_terminal {len([m for m in _read_all(TO_TERMINAL) if not m.get('acked')])}건 미확인")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("post"); p.add_argument("text"); p.add_argument("--queue", action="store_true")
    sub.add_parser("read"); sub.add_parser("ack"); sub.add_parser("flush"); sub.add_parser("status")
    args = ap.parse_args()
    return {"post": cmd_post, "read": cmd_read, "ack": cmd_ack,
            "flush": cmd_flush, "status": cmd_status}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
