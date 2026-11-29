#!/usr/bin/env bash
# CG577 러너 — CG576 의 돈 신호(Δ+0.3543%p, t 3.78)가 **배포 가능한 진입 경로**에서 살아남는가.
#
# 배경(실측 2026-11-30 01:29): LBL_overnight_h1 이 공정 대조 LBL_close_h1 을
#   entry=close · exit=next_open 에서 짝 Δ+0.3543%p(t 3.78, n 260, folds 4/5) 로 이겼다.
#   그러나 entry=close 는 '신호일 종가 매수' 가정이고, 라이브 트레이더는 **장중 현재가 진입**이다.
#   게다가 exit=next_open 은 하루 보유(익일 시가 청산)라 '단타' 계약과 다르다.
# → 같은 덤프(CG576 산출물)로 진입 경로만 바꿔 재측정한다(재학습 없음 → 폴드·시드·행 도메인 동일).
#   A) entry=next_open, exit=next_close  : 익일 시가 진입 → 당일 종가 청산 = 라이브 단타 경로
#   B) entry=next_open, exit=open_h1 h=1 : 익일 시가 진입 → 그 다음 거래일 시가 청산 = 1일 보유(주문 가능 시점)
#
# 판정 파일(구동기 metric=money_pair 경로) = A (단타 경로). B 는 기록용.
set -euo pipefail
cd /home/jhshi/analyist_dd

for f in scripts/_cg576_LBL_overnight_h1.jsonl scripts/_cg576_LBL_close_h1.jsonl; do
  [ -s "$f" ] || { echo "치명: 덤프 없음 $f — CG576 산출물 필요"; exit 1; }
done

echo "[$(date '+%F %T')] CG577 A) entry=next_open · exit=same_day (단타 경로: 당일 시가→종가)"
docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/fillable_topk_expectancy.py \
  --arm-jsonl /app/scripts/_cg576_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
  --control-jsonl /app/scripts/_cg576_LBL_close_h1.jsonl --control-tag LBL_close_h1 \
  --k 3,5,10 --entry next_open --exit same_day --horizon 1 --max-day-chg 25 --min-value 1e9 \
  --json-out /app/reports/overnight/cg577_money_sameday.json'
python3 - <<'PY'
import json
p="services/xgboost-ml/reports/overnight/cg577_money_sameday.json"
d=json.load(open(p))
n=d["conditions"]["fillable"]["k"]["10"]["arm"]["n"]
print(f"[CG577 A 검증] k=10 세션수={n}")
assert n > 100, f"치명: 세션수가 {n} — exit= same_day 경로가 비었다(측정기 회귀)"
PY

echo "[$(date '+%F %T')] CG577 B) entry=next_open · exit=open_h1 h=1 (1일 보유)"
docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/fillable_topk_expectancy.py \
  --arm-jsonl /app/scripts/_cg576_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
  --control-jsonl /app/scripts/_cg576_LBL_close_h1.jsonl --control-tag LBL_close_h1 \
  --k 3,5,10 --entry next_open --exit open_h1 --horizon 1 --max-day-chg 25 --min-value 1e9 \
  --json-out /app/reports/overnight/cg577_money_hold1.json'

echo "[$(date '+%F %T')] CG577 C) 판정 파일 = A 복사"
cp -f services/xgboost-ml/reports/overnight/cg577_money_sameday.json \
      services/xgboost-ml/reports/overnight/cg577_money.json
echo "[$(date '+%F %T')] CG577 완료"
