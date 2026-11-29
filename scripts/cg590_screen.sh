#!/usr/bin/env bash
# CG590 — 널(풀평균) 초과 엣지의 최근 국면 arm 스크린.
# CG588/589 실측(익일시가 청산·h1): 전기간 Δ vs 풀 +0.23%p(4/5폴드) 였으나 최근 폴드에서 0.
# 여기서는 배포가능 arm(h5 계열)을 같은 프로토콜로 최근 2폴드에서 채점한다.
# 판정 파일 = cg590_CO_smooth_d1_h5_fold5.json (구동기 judge_fillable_topk_vs_pool 스키마)
set -u
cd /home/jhshi/analyist_dd || exit 1
OUT=/app/reports/overnight

run() { # $1=arm $2=horizon $3=stride $4=date_from $5=date_to $6=tag
  docker exec stock_xgboost_ml sh -c "cd /app && OMP_NUM_THREADS=2 timeout 900 python -u scripts/fillable_topk_expectancy.py \
    --arm-jsonl /app/reports/overnight/cg572_fresh_po.jsonl --arm-tag $1 \
    --control-jsonl /app/reports/overnight/cg572_fresh_po.jsonl --control-tag LS_quant_q30_h5 \
    --k 3,5 --stride $3 --entry close --exit next_open --horizon $2 --min-value 5e9 \
    --date-from $4 --date-to $5 --fee-buy 0.001 --fee-sell 0.001 --tax-sell 0.002 \
    --json-out $OUT/$6.json" || echo "[FAIL] $6"
}

F4A=2026-07-13; F4B=2026-09-16
F5A=2026-09-17; F5B=2026-11-25

for arm in CO_smooth_d1_h5 CO_rank_smooth_d1_h5 HP_d1_lr05_h5; do
  run "$arm" 5 5 "$F4A" "$F4B" "cg590_${arm}_fold4"
  run "$arm" 5 5 "$F5A" "$F5B" "cg590_${arm}_fold5"
done

# 대조: h1 arm (CG588/589 와 같은 프로토콜)
run LBL_overnight_h1 1 1 "$F4A" "$F4B" "cg590_LBL_overnight_h1_fold4"
run LBL_overnight_h1 1 1 "$F5A" "$F5B" "cg590_LBL_overnight_h1_fold5"

echo "[cg590] done"
