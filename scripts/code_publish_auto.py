"""trader-agent 코드 변경 감지 → 자동 버전 증가 → 배포 저장소(app/) 게시.

WHY(2026-11-30 사용자 요청): 고객 PC 가 장전에 피드와 함께 코드도 자동으로 받으려면
**게시 자체가 자동**이어야 한다. 지금은 publish_code_github.py 를 사람이 버전 지정해
돌려야 해서, 코드를 고쳐도 고객은 구버전을 계속 쓴다.

동작:
  1) trader-agent 소스(trader_core/runner/bridge + 진입점)의 sha256 을 계산
  2) 배포 저장소 app/ 의 내용 sha256 과 비교 — 같으면 아무것도 하지 않음(무음)
  3) 다르면 현재 VERSION 의 patch+1 로 게시(커밋·푸시)

사용:
    python3 scripts/code_publish_auto.py            # 변경 있으면 게시
    python3 scripts/code_publish_auto.py --dry-run  # 판정만
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys

PUBLISHER = "/home/jhshi/analyist_dd/scripts/publish_code_github.py"
APP_DEFAULT = "/mnt/c/Users/jhshi/trader-agent"
REPO_DEFAULT = "/home/jhshi/trader-feed"


def _load_publisher():
    spec = importlib.util.spec_from_file_location("publish_code_github", PUBLISHER)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["publish_code_github"] = mod
    spec.loader.exec_module(mod)
    return mod


def _files_digest(pairs) -> str:
    """(rel, full) 목록 → 내용 sha256. **경로 순으로 정렬한 'rel:hash' 문자열**의 해시.

    이전 구현은 파일을 읽는 순서에 의존해, 같은 내용인데도 소스(collect)와
    번들(os.walk)의 순서가 달라 매번 '변경됨'으로 오판했다(2026-11-30: 1.0.4 직후 1.0.5).
    """
    items = []
    for rel, full in pairs:
        with open(full, "rb") as fh:
            items.append("{0}:{1}".format(rel, hashlib.sha256(fh.read()).hexdigest()))
    items.sort()
    return hashlib.sha256("\n".join(items).encode()).hexdigest()


def source_hash(mod, app_dir: str) -> str:
    return _files_digest(mod.collect(app_dir))


def bundle_hash(repo_dir: str) -> str:
    root = os.path.join(repo_dir, "app")
    if not os.path.isdir(root):
        return ""
    pairs = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for fn in sorted(filenames):
            if fn in ("VERSION", "BUILD_INFO.json"):
                continue
            full = os.path.join(dirpath, fn)
            pairs.append((os.path.relpath(full, root).replace("\\", "/"), full))
    return _files_digest(pairs)


def bump(version: str) -> str:
    parts = version.strip().split(".")
    if len(parts) != 3 or not all(p.isdigit() for p in parts):
        return "1.0.0"
    return "{0}.{1}.{2}".format(parts[0], parts[1], int(parts[2]) + 1)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-dir", default=APP_DEFAULT)
    ap.add_argument("--repo-dir", default=REPO_DEFAULT)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    mod = _load_publisher()
    src = source_hash(mod, args.app_dir)
    cur = bundle_hash(args.repo_dir)
    version_path = os.path.join(args.repo_dir, "app", "VERSION")
    try:
        cur_version = open(version_path, encoding="utf-8").read().strip()
    except OSError:
        cur_version = "1.0.0"

    if src == cur:
        print(json.dumps({"ok": True, "unchanged": True, "version": cur_version,
                          "sha": src[:12]}, ensure_ascii=False))
        return 0

    new_version = bump(cur_version)
    if args.dry_run:
        print(json.dumps({"ok": True, "dry_run": True, "would_publish": new_version,
                          "old_sha": cur[:12], "new_sha": src[:12]}, ensure_ascii=False))
        return 0
    out = mod.publish(args.app_dir, args.repo_dir, new_version)
    out["sha"] = src[:12]
    print(json.dumps(out, ensure_ascii=False))
    return 0 if out.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(main())
