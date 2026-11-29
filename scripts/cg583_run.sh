#!/usr/bin/env bash
# CG583 러너 — 국면 게이트(trailing_pool)를 **현행 h5 챔피언 계열 경로**에 적용하면 절대 순기대가 오르는가.
#
# 계기: CG581/582 에서 게이트가 익일시가(종가매수) 후보의 뒤 절반을 +0.17~+0.23%p 로 되돌렸다.
#   현행 라이브 경로는 h5(종가→5일 뒤 종가)이고 전방 성적표 실측(2026-11-30)은
#   h5 체결 top10 −4.411% vs 풀 −2.833%(18d) · h1 +0.522% vs 풀 +0.023% 로 경로별 부호가 갈린다.
#   게이트가 '언제 사는가'를 고치는 레버라면 h5 에서도 절대값이 개선되어야 한다(실행계약 변경 없음 = 승인 불필요).
#
# 주의: h5 는 보유창 중첩 → --stride 1 로 재면 t 가 낙관적이다. 두 값을 병기한다(stride 5 = 엄격, stride 1 = 관행).
set -euo pipefail
cd /home/jhshi/analyist_dd
[ -s scripts/_cg576_LS_quant_q30_h5.jsonl ] || { echo "치명: 덤프 없음"; exit 1; }

run () {  # $1=tag $2=gate(on|off) $3=stride
  local g=""
  [ "$2" = "on" ] && g="--gate-rule trailing_pool --gate-days 5 --gate-min-pct 0"
  docker exec stock_xgboost_ml sh -c "cd /app && python scripts/fillable_topk_expectancy.py \
    --arm-jsonl /app/scripts/_cg576_LS_quant_q30_h5.jsonl --arm-tag LS_quant_q30_h5 \
    --control-jsonl /app/scripts/_cg576_LBL_close_h1.jsonl --control-tag LBL_close_h1 \
    --k 5,10 --entry close --exit close_h --horizon 5 --stride $3 --max-day-chg 25 --min-value 5e9 $g \
    --json-out /app/reports/overnight/cg583_h5_$1_s$3.json"
}

echo "[$(date '+%F %T')] CG583 계열A stride=1(관행) 게이트 OFF/ON"
# 주의: $1 에 _s$3 를 또 붙이면 cg583_h5_off_s1_s1.json 이 되어 아래 cp 가 실패한다(실측 03:07 rc=1).
run off off 1
run on  on  1
echo "[$(date '+%F %T')] CG583 계열B stride=5(엄격·겹침 제거) 게이트 OFF/ON"
run off off 5
run on  on  5
cp -f services/xgboost-ml/reports/overnight/cg583_h5_on_s1.json \
      services/xgboost-ml/reports/overnight/cg583_h5_gate_s1.json
echo "[$(date '+%F %T')] CG583 완료"
