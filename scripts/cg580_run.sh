#!/usr/bin/env bash
# CG580 러너 — CG579 의 '최근 절반 소멸'(50억 tier k=10 앞 +0.527 / 뒤 −0.150, 대조 뒤 −0.186)이
# **갭 가격이 사라진 것**인지 **신호가 죽은 것**인지 분리한다.
#
# 논리: CG576/579 의 청산은 next_open(익일 시가)이라 보유가 '갭 한 구간'뿐이다. 최근 절반에서
#   arm·대조가 함께 음수면 시장 전체의 익일 갭이 음수(beta)이거나 갭 프리미엄이 소진된 것이다.
#   청산을 **익일 종가**(close→next_close, 1일 보유)로 늘리면 갭 이후의 장중 드리프트까지 잡는다.
#   · 뒤 절반 Δ 가 살아나면 → 신호는 살아 있고 '갭 구간'만 소진된 것(보유 확대 레버).
#   · 뒤 절반도 0 이면 → 신호 자체가 죽은 것(라벨 축 완전 종결).
#
# 판정 파일(구동기 metric=money_pair) = 50억 tier(실행 최소선).
set -euo pipefail
cd /home/jhshi/analyist_dd

for f in scripts/_cg576_LBL_overnight_h1.jsonl scripts/_cg576_LBL_close_h1.jsonl; do
  [ -s "$f" ] || { echo "치명: 덤프 없음 $f"; exit 1; }
done

run () {  # $1=tag $2=min-value
  docker exec stock_xgboost_ml sh -c "cd /app && python scripts/fillable_topk_expectancy.py \
    --arm-jsonl /app/scripts/_cg576_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
    --control-jsonl /app/scripts/_cg576_LBL_close_h1.jsonl --control-tag LBL_close_h1 \
    --k 3,5,10 --entry close --exit next_close --horizon 1 --max-day-chg 25 --min-value $2 \
    --json-out /app/reports/overnight/cg580_money_$1.json"
}

echo "[$(date '+%F %T')] CG580 ① 10억 tier · entry=close · exit=next_close(1일 보유)"
run v1e9 1e9
echo "[$(date '+%F %T')] CG580 ② 50억 tier(판정)"
run v5e9 5e9
cp -f services/xgboost-ml/reports/overnight/cg580_money_v5e9.json \
      services/xgboost-ml/reports/overnight/cg580_money.json
echo "[$(date '+%F %T')] CG580 완료"
