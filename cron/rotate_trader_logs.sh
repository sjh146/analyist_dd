#!/usr/bin/env bash
# trader-agent 로그 회전 (일 1회, 장 마감 후).
# 활성 로그는 복사 후 잘라내고(copytruncate), 오래된 회전본은 gzip 한다.
# Windows 에서 열려 있는 파일은 잘라내기가 실패할 수 있으므로 **실패는 조용히 넘긴다**.
set -uo pipefail
REPO=/mnt/c/Users/jhshi/trader-agent
MAX_MB=${MAX_MB:-2}          # 이 크기를 넘으면 회전
KEEP_DAYS=${KEEP_DAYS:-14}   # 이 기간 지난 gz 삭제
stamp=$(date +%Y%m%d_%H%M%S)
rotated=0; failed=0

for f in "$REPO"/runner.log "$REPO"/loop_sup.log "$REPO"/loop.out.log \
         "$REPO"/bridge.log "$REPO"/bridge.out.log "$REPO"/bridge_sup.log; do
  [ -f "$f" ] || continue
  size_mb=$(( $(stat -c%s "$f" 2>/dev/null || echo 0) / 1048576 ))
  [ "$size_mb" -ge "$MAX_MB" ] || continue
  out="$f.$stamp"
  if cp "$f" "$out" 2>/dev/null && : > "$f" 2>/dev/null; then
    gzip -f "$out" 2>/dev/null || true
    rotated=$((rotated+1))
  else
    rm -f "$out" 2>/dev/null
    failed=$((failed+1))
  fi
done

# 이미 회전된 큰 파일 압축
for f in "$REPO"/*.log.[0-9]*; do
  [ -f "$f" ] || continue
  case "$f" in *.gz) continue;; esac
  gzip -f "$f" 2>/dev/null && rotated=$((rotated+1)) || true
done

# 오래된 회전본 삭제
find "$REPO" -maxdepth 1 -name '*.log.*.gz' -mtime +"$KEEP_DAYS" -delete 2>/dev/null || true

[ "$rotated" -gt 0 ] && echo "로그 회전 ${rotated}건 (실패 ${failed}건 · 활성 파일은 잠금 시 건너뜀)"
exit 0
