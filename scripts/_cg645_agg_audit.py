#!/usr/bin/env python3
"""CG645 — 야간 실험기록 901개의 집계 성질 감사 (시드앙상블 · 날짜내 AUC · 폴드추세).

WHY: 등록 기준선 0.5406(스윕, panel_420_asofpatch)과 배포 챔피언 robust 0.4807(머니 프로토콜)이
0.06 벌어져 있는데, 이 격차가 '집계 방식'에서 오는지 아무도 분해하지 않았다. 세 후보를 잰다:
  ① 시드앙상블: ens_pooled_auc(시드평균 예측의 AUC) − mean(시드별 AUC 평균)
     → + 면 '시드 N개 평균 서빙'이 즉시 배포 레버.
  ② 날짜내 vs pooled: daily_auc_mean(날짜별 횡단면 AUC 평균) − mean
     → 크게 음이면 기록 AUC 는 날짜간 혼합 인공물(라이브는 날짜내 순위만 쓴다).
  ③ 폴드추세: 마지막 폴드 − 첫 폴드 (≥4폴드 실험)
     → 체계적으로 음이면 엣지 감쇠(최근 데이터에서 신호가 죽는 중).

읽기 전용 · 학습 없음 · 수 초.

사용: python3 scripts/_cg645_agg_audit.py [--json-out data/reports/cg645_agg_audit.json]
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import statistics as st

ROOTS = ("services/xgboost-ml/reports/overnight/*.jsonl", "reports/overnight/*.jsonl")


def _iter_records():
    for pat in ROOTS:
        for f in glob.glob(pat):
            try:
                lines = open(f, encoding="utf-8").read().splitlines()
            except OSError:
                continue
            for line in lines:
                line = line.strip()
                if not line:
                    continue
                try:
                    r = json.loads(line)
                except Exception:
                    continue
                if isinstance(r, dict) and isinstance(r.get("folds"), dict) and r["folds"]:
                    yield os.path.basename(f), r


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json-out", default="data/reports/cg645_agg_audit.json")
    args = ap.parse_args()

    ens_d, daily_d, trend_d = [], [], []
    n_rec = 0
    for _fname, r in _iter_records():
        folds = r["folds"]
        ms = [v.get("mean") for v in folds.values() if isinstance(v, dict)]
        if not ms or any(m is None for m in ms):
            continue
        n_rec += 1
        es = [v.get("ens_pooled_auc") for v in folds.values()
              if isinstance(v, dict) and v.get("ens_pooled_auc") is not None]
        ds = [v.get("daily_auc_mean") for v in folds.values()
              if isinstance(v, dict) and v.get("daily_auc_mean") is not None]
        if es:
            ens_d.append(sum(es) / len(es) - sum(ms) / len(ms))
        if ds:
            daily_d.append(sum(ds) / len(ds) - sum(ms) / len(ms))
        ks = sorted(folds)
        if len(ks) >= 4:
            first, last = folds[ks[0]].get("mean"), folds[ks[-1]].get("mean")
            if first is not None and last is not None:
                trend_d.append(last - first)

    def _summ(xs):
        if not xs:
            return {"n": 0}
        return {
            "n": len(xs),
            "mean": round(st.mean(xs), 5),
            "median": round(st.median(xs), 5),
            "min": round(min(xs), 5),
            "max": round(max(xs), 5),
            "pos": sum(1 for x in xs if x > 0),
        }

    out = {
        "n_experiment_records": n_rec,
        "ens_pooled_minus_mean": _summ(ens_d),
        "daily_minus_pooled": _summ(daily_d),
        "fold_trend_last_minus_first": _summ(trend_d),
        "reading": {
            "ens_pooled_minus_mean": "+0.01 이상이면 시드앙상블 서빙이 배포 레버",
            "daily_minus_pooled": "−0.02 이하면 기록 AUC 가 날짜혼합 인공물",
            "fold_trend_last_minus_first": "체계적 음이면 엣지 감쇠",
        },
    }
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if args.json_out:
        os.makedirs(os.path.dirname(args.json_out), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
