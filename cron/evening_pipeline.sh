#!/bin/bash

# --- 중복 실행 방지 (2026-11-30) -------------------------------------- #
# 이전 실행이 끝나지 않았으면 이번 회차는 건너뛴다(요청 중복·DB 잠금 경합 방지).
exec 9>"/tmp/cronguard_$(basename "$0").lock"
flock -n 9 || { echo "[skip $(date '+%F %T')] 이전 실행이 아직 진행 중"; exit 0; }
# ---------------------------------------------------------------------- #
# analyist_dd 크론 래퍼 (프로덕션 재현)
set -a; . /home/dduckbeagy/analyist_dd/.env; set +a
# 호스트 프로세스는 컨테이너 네트워크 밖 → 호스트 매핑 포트로 접속
export POSTGRES_HOST=127.0.0.1 POSTGRES_PORT=5434
cd /home/dduckbeagy/analyist_dd || exit 1
exec bash scripts/full_pipeline_dd.sh
