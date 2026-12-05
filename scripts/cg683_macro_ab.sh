#!/usr/bin/env bash
# CG683 — 거시 블록 수리 A/B (원본 패널 vs ppi/cpi 수리 패널), 같은 폴드·같은 시드.
set -uo pipefail
cd /home/jhshi/analyist_dd
LOG=data/reports/me_cycle/logs/cg683.log
mkdir -p data/reports/me_cycle/logs
exec >>"$LOG" 2>&1
echo "[$(date '+%F %T')] CG683 start (load=$(cut -d' ' -f1 /proc/loadavg))"
CTL='cd /app && OMP_NUM_THREADS=4 timeout 5400 python -u scripts/wf_label_sweep.py --panel /app/app/models/wf/panel_prod200_v6o_mho.npz --folds 5 --seeds 3 --only CO_core30_h5 --out /app/reports/overnight/cg683_ctl.jsonl --summary-out /app/reports/overnight/cg683_ctl_summary.json'
FIX='cd /app && OMP_NUM_THREADS=4 timeout 5400 python -u scripts/wf_label_sweep.py --panel /app/app/models/wf/panel_prod200_v6o_mho_macofix.npz --folds 5 --seeds 3 --only CO_core30_h5 --out /app/reports/overnight/cg683_fix.jsonl --summary-out /app/reports/overnight/cg683_fix_summary.json'
docker exec stock_xgboost_ml sh -c "$CTL"; echo "[$(date '+%F %T')] ctl rc=$?"
docker exec stock_xgboost_ml sh -c "$FIX"; echo "[$(date '+%F %T')] fix rc=$?"
echo "[$(date '+%F %T')] CG683 done"
