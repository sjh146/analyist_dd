#!/usr/bin/env bash
# CG581 러너 — CG580 결론('신호 사망'이 아니라 '최근 절반 절대 음수')에서 남은 유일한 저비용 레버:
# **진입 시점에 알 수 있는 국면 게이트**(trailing_pool, CG304)가 최근 절반의 절대 기대를 양(+)으로 되돌리는가.
#
# 근거: CG579/580 실측(2026-11-30 02:1x, 50억 tier)
#   exit=next_open : k=10 Δ+0.2174(t 2.56) 앞 +0.527 / 뒤 −0.150 (대조 뒤 −0.186)
#   exit=next_close: k=10 Δ+0.1130(t 0.77) 앞 +0.472 / 뒤 −0.246
#   → 초과수익(Δ)은 앞 절반에 집중, 뒤 절반은 arm 절대도 음수 → '어느 세션에 사는가'가 관건.
#   trailing_pool 게이트는 과거 5세션 풀수익(종가만 사용, lookahead 없음)이 양(+)인 날만 채점한다.
#
# 판정 파일(구동기 metric=money_pair) = 50억 tier 게이트 ON.
set -euo pipefail
cd /home/jhshi/analyist_dd
for f in scripts/_cg576_LBL_overnight_h1.jsonl scripts/_cg576_LBL_close_h1.jsonl; do
  [ -s "$f" ] || { echo "치명: 덤프 없음 $f"; exit 1; }
done

run () {  # $1=tag $2=min-value
  docker exec stock_xgboost_ml sh -c "cd /app && python scripts/fillable_topk_expectancy.py \
    --arm-jsonl /app/scripts/_cg576_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
    --control-jsonl /app/scripts/_cg576_LBL_close_h1.jsonl --control-tag LBL_close_h1 \
    --k 3,5,10 --entry close --exit next_open --horizon 1 --max-day-chg 25 --min-value $2 \
    --gate-rule trailing_pool --gate-days 5 --gate-min-pct 0.0 \
    --json-out /app/reports/overnight/cg581_money_gate_$1.json"
}

echo "[$(date '+%F %T')] CG581 ① 10억 tier · trailing_pool 게이트 ON"
run v1e9 1e9
echo "[$(date '+%F %T')] CG581 ② 50억 tier(판정) · trailing_pool 게이트 ON"
run v5e9 5e9
cp -f services/xgboost-ml/reports/overnight/cg581_money_gate_v5e9.json \
      services/xgboost-ml/reports/overnight/cg581_money.json
echo "[$(date '+%F %T')] CG581 완료"
