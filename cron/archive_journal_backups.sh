#!/usr/bin/env bash
# journal 백업 압축 (2026-11-30 사용자 승인: 최근 2개만 남기고 나머지 gzip)
# 안전 원칙: 압축 파일 검증(tar -tzf / gzip -t)에 성공한 원본만 삭제한다.
set -uo pipefail
J=/mnt/c/Users/jhshi/trader-agent/journal
ARCH="$J/archive"
mkdir -p "$ARCH"
stamp=$(date +%Y%m%d)
before=$(du -sb "$J" | cut -f1)
ok=0; fail=0

for d in "$J"/backup_adopt069510_20261126_1012 "$J"/backup_exitfix_20261120_1518 \
         "$J"/backup_adopt068050_20261120_1516 "$J"/backup_presale_20261111_1543 \
         "$J"/backup_20260928_135316; do
  [ -d "$d" ] || continue
  name=$(basename "$d")
  out="$ARCH/$name.tar.gz"
  if tar -czf "$out" -C "$J" "$name" 2>/dev/null && tar -tzf "$out" >/dev/null 2>&1; then
    rm -rf "$d"; ok=$((ok+1)); echo "압축 $name → $(du -h "$out" | cut -f1)"
  else
    rm -f "$out"; fail=$((fail+1)); echo "실패 $name (원본 유지)"
  fi
done

for f in "$J"/trade_journal.sqlite3.bak* "$J"/paper_20260928.sqlite3 "$J"/paper_20260928.sqlite3-shm "$J"/paper_20260928.sqlite3-wal; do
  [ -f "$f" ] || continue
  case "$f" in *.gz) continue;; esac
  if gzip -c "$f" > "$f.gz" 2>/dev/null && gzip -t "$f.gz" 2>/dev/null; then
    sz=$(stat -c%s "$f"); rm -f "$f"; ok=$((ok+1))
    echo "압축 $(basename "$f") ($((sz/1048576))MB) → $(du -h "$f.gz" | cut -f1)"
  else
    rm -f "$f.gz"; fail=$((fail+1)); echo "실패 $(basename "$f") (원본 유지)"
  fi
done

after=$(du -sb "$J" | cut -f1)
echo "---"
echo "압축 ${ok}건 · 실패 ${fail}건"
awk -v a="$before" -v b="$after" 'BEGIN{printf "journal %.0fMB → %.0fMB (%.0fMB 회수)\n", a/1048576, b/1048576, (a-b)/1048576}'
