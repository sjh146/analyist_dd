#!/usr/bin/env bash
# CG576 러너 — CG575 의 돈 신호(Δ+0.2639%p, t 3.01)가 '라벨-청산 정합'인지 '알파'인지 분리한다.
#
# 배경(실측 2026-11-30 01:22): CG575 에서 LBL_overnight_h1(익일시가 라벨)이 대조 LS_quant_q30_h5
# (h5 종가→종가 라벨)를 익일시가 청산에서 짝 Δ+0.2639%p(t 3.01)로 이겼다. 그러나 대조군의 라벨
# 지평(5일)과 청산 지평(1일)이 어긋나 있어, 이득이 '라벨과 청산을 맞춘 효과'인지 '새 알파'인지 불리다.
# → 같은 h1 라벨(LBL_close_h1)을 **공정 대조군**으로 놓고 같은 청산에서 다시 짝 비교한다.
#
# 출력: services/xgboost-ml/reports/overnight/cg576_money_fair.json  (구동기 판정 파일)
set -euo pipefail
cd /home/jhshi/analyist_dd

echo "[$(date '+%F %T')] CG576 ① 스윕(3 arm × 5폴드 × 5시드, 전 유니버스 덤프)"
docker exec stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=2 timeout 4200 python -u scripts/wf_label_sweep.py \
  --panel /app/app/models/wf/panel_prod200_v6o_mho.npz --days 420 --folds 5 --seeds 5 \
  --only LS_quant_q30_h5,LBL_close_h1,LBL_overnight_h1 \
  --dump-preds /app/scripts/_cg576_preds.jsonl --dump-all-codes \
  --out /app/reports/overnight/cg576_wf.jsonl \
  --summary-out /app/reports/overnight/cg576_wf_summary.json'

echo "[$(date '+%F %T')] CG576 ② 덤프 분할"
[ -s scripts/_cg576_preds.jsonl ] || { echo "치명: 덤프 없음 — ① 의 산출물이 비었다"; exit 1; }
python3 scripts/cg575_split_preds.py --src scripts/_cg576_preds.jsonl --outdir scripts --prefix _cg576

echo "[$(date '+%F %T')] CG576 ③a 공정 대조: overnight vs close_h1 (같은 h1 라벨·같은 청산)"
docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/fillable_topk_expectancy.py \
  --arm-jsonl /app/scripts/_cg576_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
  --control-jsonl /app/scripts/_cg576_LBL_close_h1.jsonl --control-tag LBL_close_h1 \
  --k 3,5,10 --exit next_open --horizon 1 --max-day-chg 25 --min-value 1e9 \
  --json-out /app/reports/overnight/cg576_money_closeh1.json'

echo "[$(date '+%F %T')] CG576 ③b 기록용: overnight vs h5 라벨 대조(CG575 재현)"
docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/fillable_topk_expectancy.py \
  --arm-jsonl /app/scripts/_cg576_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
  --control-jsonl /app/scripts/_cg576_LS_quant_q30_h5.jsonl --control-tag LS_quant_q30_h5 \
  --k 3,5,10 --exit next_open --horizon 1 --max-day-chg 25 --min-value 1e9 \
  --json-out /app/reports/overnight/cg576_money_h5ctl.json'

echo "[$(date '+%F %T')] CG576 ④ ③a 를 판정 파일로 복사(구동기 metric=money_pair 경로)"
cp -f services/xgboost-ml/reports/overnight/cg576_money_closeh1.json \
      services/xgboost-ml/reports/overnight/cg576_money_fair.json
echo "[$(date '+%F %T')] CG576 완료"
