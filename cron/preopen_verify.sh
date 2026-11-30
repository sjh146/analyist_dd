#!/usr/bin/env bash
# 개장 전 자동 점검 (평일 08:43) — 고객 배포 사슬이 실제로 완성됐는지 확인한다.
# 정상이면 아무것도 출력하지 않는다(no_agent 무음). 문제일 때만 한 줄씩 알린다.
set -uo pipefail
REPO=/home/jhshi/analyist_dd
FEEDREPO=/home/jhshi/trader-feed
PY=/usr/bin/python3
today=$(date +%F)
warn=()

# 1) 시장확률 (07:50 크론)
"$PY" - "$today" <<'PY' || warn+=("시장확률: 오늘자 예측 없음 (07:50 크론 확인)")
import json, sys
from datetime import date
today = sys.argv[1]
try:
    d = json.load(open("/home/jhshi/analyist_dd/data/state/market_probability.json", encoding="utf-8"))
except Exception:
    sys.exit(1)
idx = d.get("index") or {}
k = idx.get("KOSDAQ") or {}
if str(k.get("target_date")) != today:
    sys.exit(1)
if not (0 < float(k.get("p_up") or 0) < 1):
    sys.exit(1)
PY

# 2) 피드 파일 (08:35 단타 파이프라인)
"$PY" - <<'PY' || warn+=("피드: market_probability/단타후보 누락 또는 ATR 밴드 이탈")
import json, sys
try:
    d = json.load(open("/home/jhshi/analyist_dd/data/feed/screener_latest.json", encoding="utf-8"))
except Exception:
    sys.exit(1)
if "market_probability" not in d:
    sys.exit(1)
items = ((d.get("candidates") or {}).get("daytrading") or {}).get("items") or []
if not items:
    sys.exit(1)
bad = [c["stock_code"] for c in items
       if c.get("atr_pct") is not None and not (0.0475 <= float(c["atr_pct"]) <= 0.1031)]
if bad:
    sys.exit(1)
PY

# 3) 배포 저장소: 코드 최신 + 피드 오늘자 + 원격 동기화
"$PY" - <<'PY' || warn+=("trader-feed: deploy/latest.json 이 오늘자 아님 또는 코드 미게시")
import json, os, subprocess, sys
from datetime import date
repo = "/home/jhshi/trader-feed"
try:
    d = json.load(open(os.path.join(repo, "deploy/latest.json"), encoding="utf-8"))
except Exception:
    sys.exit(1)
gen = str(d.get("generated_at") or "")[:10]
if gen != date.today().isoformat():
    sys.exit(1)
if "market_probability" not in d:
    sys.exit(1)
out = subprocess.run(["git", "-C", repo, "status", "--porcelain"], capture_output=True, text=True)
if out.stdout.strip():
    sys.exit(1)
PY

# 4) 코드 게시 확인 (08:38) — 소스와 번들이 일치해야 한다
out=$("$PY" "$REPO/scripts/code_publish_auto.py" --dry-run 2>/dev/null | tail -1)
case "$out" in
  *'"unchanged": true'*) : ;;
  *) warn+=("코드: trader-feed app/ 이 최신 소스와 불일치 (08:38 게시 실패?)") ;;
esac

# 5) 원격 푸시 확인
if ! git -C "$FEEDREPO" fetch -q origin main 2>/dev/null; then
  warn+=("git: origin fetch 실패 (네트워크·인증 확인)")
else
  if [ "$(git -C "$FEEDREPO" rev-parse HEAD)" != "$(git -C "$FEEDREPO" rev-parse origin/main)" ]; then
    warn+=("git: trader-feed 로컬과 origin/main 불일치 (push 확인)")
  fi
fi

# 6) 고객 관점 모의 sync (코드 설치 없이 피드만 검증)
tmp=$(mktemp -d)
"$PY" - "$tmp" <<'PY' >/dev/null 2>&1 || warn+=("클라이언트 sync 모의실패 (피드 검증 단계)")
import json, os, subprocess, sys
tmp = sys.argv[1]
cfg = {"repo_dir": "/home/jhshi/trader-feed", "feed_out": os.path.join(tmp, "screener.json"),
       "install_code": False, "max_age_hours": 100000, "git_exe": "git"}
cp = os.path.join(tmp, "config.json")
open(cp, "w", encoding="utf-8").write(json.dumps(cfg))
r = subprocess.run([sys.executable, "/home/jhshi/trader-feed/client/sync_feed.py",
                    "--config", cp, "--skip-git"], capture_output=True, text=True)
sys.exit(0 if r.returncode == 0 else 1)
PY
rm -rf "$tmp"

if [ ${#warn[@]} -gt 0 ]; then
  echo "개장 전 점검 경고 $(date '+%H:%M')"
  for w in "${warn[@]}"; do echo "  - $w"; done
  exit 1
fi
exit 0
