#!/usr/bin/env bash
# CG582 러너 — CG581 국면 게이트 후보를 **실계좌 정수주**로 환산한다(capital_topk_sim + trailing_pool 게이트).
#
# 근거: CG581(2026-11-30 02:23, 50억 tier) 게이트 ON k=10 arm 절대 +0.293%p(t 2.12 · 짝Δ +0.312 t 3.51 ·
#   분할 [+0.354/+0.233]) · k=5 +0.351(t 2.43). CG579 자본 시뮬(게이트 OFF·24.7만원·k4): 계좌 +0.1988%/세션
#   이나 충전율 0.486·투입 0.408·미매수 세션 94.6% → 게이트를 켜면 세션이 줄어 충전율이 더 떨어질 수 있다.
set -euo pipefail
cd /home/jhshi/analyist_dd
[ -s scripts/_cg576_LBL_overnight_h1.jsonl ] || { echo "치명: 덤프 없음"; exit 1; }

run () {  # $1=k $2=gate(on|off)
  local g=""
  [ "$2" = "on" ] && g="--gate-rule trailing_pool --gate-days 5 --gate-min-pct 0"
  docker exec stock_xgboost_ml sh -c "cd /app && python scripts/capital_topk_sim.py \
    --arm-jsonl /app/scripts/_cg576_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
    --k $1 --entry close --exit next_open --horizon 1 --min-value 5e9 $g \
    --capitals 247000,1000000 --json-out /app/reports/overnight/cg582_capital_k$1_$2.json"
}

for k in 4 5 10; do
  echo "[$(date '+%F %T')] CG582 k=$k 게이트 OFF(기준)"
  run "$k" off
  echo "[$(date '+%F %T')] CG582 k=$k 게이트 ON"
  run "$k" on
done

# 판정 파일 = k=5 게이트 ON(사전등록 primary k)
cp -f services/xgboost-ml/reports/overnight/cg582_capital_k5_on.json \
      services/xgboost-ml/reports/overnight/cg582_capital_gate.json
echo "[$(date '+%F %T')] CG582 완료"
