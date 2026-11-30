#!/usr/bin/env bash
# 코드 자동 게시 (평일 08:40, 고객 sync 08:45 전).
# trader-agent 소스가 바뀌었으면 patch 버전을 올려 trader-feed/app/ 에 푸시한다.
# 변경이 없으면 아무것도 출력하지 않는다(무음).
set -uo pipefail
REPO=/home/jhshi/analyist_dd
OUT=$(cd "$REPO" && timeout 300 /usr/bin/python3 scripts/code_publish_auto.py 2>&1 | tail -1)
python3 - "$OUT" <<'PY'
import json, sys
try:
    d = json.loads(sys.argv[1])
except Exception:
    print(sys.argv[1]); raise SystemExit(0)
if d.get("unchanged"):
    raise SystemExit(0)
if d.get("ok"):
    print("코드 게시 v{0} ({1} files)".format(d.get("version"), d.get("files")))
else:
    print("코드 게시 실패: {0}".format(d.get("error")))
    raise SystemExit(1)
PY
