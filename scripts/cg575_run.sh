#!/usr/bin/env bash
# CG575 러너 — LBL_overnight_h1(익일시가 라벨) arm 을 **돈 지표**로 판정한다.
#
# 왜: CG573 은 같은 축을 AUC 로 쟀고 Δ+0.0044(노이즈)였다. 그러나 이 역할의 하드규칙 ⑤는
#     "축을 닫을 때도 근거를 돈 지표로 남긴다"이다. AUC 노이즈 ≠ 돈 노이즈.
#     (실측 2026-10-02: 단일분할 AUC ↔ 다중폴드 OOS AUC 순위상관 −0.81, AUC ↔ 기대 상관 ~0)
#
# 단계: ① 같은 런에서 두 arm 학습+전 유니버스 덤프(폴드마다 **시드 평균 확률**)
#       ② 덤프를 arm 별로 분할 ③ fillable_topk_expectancy 로 세션 짝 순기대(체결성·수수료 반영)
# 출력: services/xgboost-ml/reports/overnight/cg575_money.json  ← 구동기 판정 파일(metric=money_pair)
set -euo pipefail
cd /home/jhshi/analyist_dd

echo "[$(date '+%F %T')] CG575 ① 스윕(2 arm × 5폴드 × 5시드, 전 유니버스 덤프)"
docker exec stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=2 timeout 4200 python -u scripts/wf_label_sweep.py \
  --panel /app/app/models/wf/panel_prod200_v6o_mho.npz --days 420 --folds 5 --seeds 5 \
  --only LS_quant_q30_h5,LBL_overnight_h1 \
  --dump-preds /app/scripts/_cg575_preds.jsonl --dump-all-codes \
  --out /app/reports/overnight/cg575_wf.jsonl \
  --summary-out /app/reports/overnight/cg575_wf_summary.json'

echo "[$(date '+%F %T')] CG575 ② 덤프 분할"
# 실측(2026-11-30 01:1x): 컨테이너 실행이 산출물을 남기지 않고 rc=0 으로 끝난 적이 있다(docker exec 측
# 종료 신호가 0 으로 전파). 단계 ②가 '원본 없음'으로 조용히 실패하지 않도록 파일 존재를 강제한다.
[ -s scripts/_cg575_preds.jsonl ] || { echo "치명: 덤프 없음 — ① 의 산출물이 비었다"; exit 1; }
python3 scripts/cg575_split_preds.py --src scripts/_cg575_preds.jsonl --outdir scripts

echo "[$(date '+%F %T')] CG575 ③ 돈 지표(익일시가 청산 · 체결성 25%·10억 · 수수료 왕복 0.21%p)"
docker exec stock_xgboost_ml sh -c 'cd /app && python scripts/fillable_topk_expectancy.py \
  --arm-jsonl /app/scripts/_cg575_LBL_overnight_h1.jsonl --arm-tag LBL_overnight_h1 \
  --control-jsonl /app/scripts/_cg575_LS_quant_q30_h5.jsonl --control-tag LS_quant_q30_h5 \
  --k 3,5,10 --exit next_open --horizon 1 --max-day-chg 25 --min-value 1e9 \
  --json-out /app/reports/overnight/cg575_money.json'

echo "[$(date '+%F %T')] CG575 완료 — 판정 파일: services/xgboost-ml/reports/overnight/cg575_money.json"
