#!/usr/bin/env python3
"""_cg621_backlog_add.py — CG621 등록 (KIS 전구간 봉 OHLC 피처 A/B, 20 완전일 도달 후 첫 유효 측정).

등록 근거(실측 2026-12-01 18:1x):
  · minute_bars 391봉 패널 커버 27/200(11-20~11-25) → **200/200(11-26~)**, 유니버스 473종목이 패널 200 전부 포함
  · CG388 은 봉 30 인 테이블로 판정(노이즈)했고, CG450 은 Naver close-only(idc_) 경로다 →
    **KIS 전구간 봉(OHLC·거래대금) 경로는 유효 측정이 한 번도 없었다**(CG197 은 커버 0.6% 로 측정무효 후 superseded).
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(PROJ, "docs/QUANT_MODEL_BACKLOG.json")
KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST).replace(microsecond=0).isoformat()

ITEM = {
    "id": "CG621",
    "priority": 1,
    "status": "pending",
    "kind": "experiment",
    "owner": "engineer",
    "affects_model": True,
    "metric": "baseline_protocol_gap",
    "arm": "CG621_intraday_h5",
    "arm_list": ["CG621_intraday_h5"],
    "paired_reference": "CG621_ctl_h5",
    "title": ("[데이터 축·인트라데이] KIS 전구간 봉(391봉 OHLC+거래대금) 피처의 첫 유효 A/B — "
              "커버가 200/200 이 된 뒤(11-26~) 20완전일 시점에 측정"),
    "hypothesis": (
        "지금까지 인트라데이 판정은 ① KIS 30봉 꼬리 테이블(CG388, 노이즈) ② Naver close-only 350봉(CG450) "
        "두 경로뿐이었다. 2026-12-01 18:1x 실측으로 minute_bars 전구간(391봉)이 11-26 부터 패널 200종목을 "
        "전부 덮는다(11-20~11-25 는 27/200). KIS 봉은 OHLC·거래대금을 담으므로 close-only 로는 만들 수 없는 "
        "피처(개장범위, 오전/오후 수익률차, VWAP 괴리, 후반 30분 모멘텀, 거래대금 집중도)가 가능하다. "
        "가설: 이 계열은 일봉 유도 피처에 없는 당일 미시구조 정보를 주어 h5 상대분위 AUC 를 올린다."
    ),
    "command": (
        "docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/patch_panel_intraday.py "
        "--in app/models/wf/panel_prod200_v6o_mho.npz --out app/models/wf/panel_prod200_v6o_mho_id.npz "
        "--table minute_bars --report /app/reports/overnight/cg621_patch.json && "
        "OMP_NUM_THREADS=4 timeout 5400 python -u scripts/wf_label_sweep.py "
        "--panel /app/app/models/wf/panel_prod200_v6o_mho_id.npz --folds 5 --seeds 5 "
        "--only CG621_ctl_h5,CG621_intraday_h5 --dump-preds /app/reports/overnight/cg621_both.jsonl "
        "--summary-out /app/reports/overnight/cg621_summary.json --out /app/reports/overnight/cg621_sweep.jsonl'"
    ),
    "counterfactual": ("CG621_ctl_h5 (같은 런·같은 패널·같은 5폴드×5시드·게이트 OFF top30·"
                       "인트라데이 id_* 열 제외)"),
    "success": (
        "사전등록(2026-12-01, 변경 금지): "
        "① 패치 리포트에서 id_* 열 비영 커버리지 ≥ 0.5 이고 학습행 결측률 < 20% — 미달이면 측정무효(노이즈 아님) "
        "② 짝 Δ(CG621_intraday_h5 − CG621_ctl_h5) 폴드평균 ≥ +0.02 & 양(+) 폴드 ≥ 4/5 & |짝 t| ≥ 2 → 신호 "
        "(다음 단계는 같은 런 덤프로 체결가능 순기대·수수료 0.21%p; 승격은 별도) "
        "③ Δ < +0.02 → 노이즈로 기록하고 'KIS 전구간 봉도 모델 레버 아님' → 데이터 축은 시점정합 뉴스/공시로만 이동 "
        "④ rc≠0·요약 미갱신 = 실행실패(노이즈 아님)"
    ),
    "est_minutes": 60,
    "summary_out": "services/xgboost-ml/reports/overnight/cg621_summary.json",
    "not_before": "2026-12-23T20:00:00+09:00",
    "note": (
        f"{NOW} 엔지니어 자율(장외 틱·pending 0건·규칙 4). "
        "not_before 는 표본 조건이다 — 11-26 부터 전구간일이 쌓여 20거래일째가 2026-12-23 이고, "
        "그 전 실행은 3~10일치로 IC 를 재는 무정보 실행이다(CG129/CG197 이 그 사례). "
        "대조군은 같은 패널에서 id_* 만 뺀 arm 이라 패널·행·폴드가 동일하다. "
        "⚠ CG450(12-07, Naver close-only)과 별개 판정 — 서로 다른 원천·다른 정보(가격 경로 vs 종가만)."
    ),
    "created_at": NOW,
    "updated_at": NOW,
}

d = json.load(open(PATH, encoding="utf-8"))
items = d["items"]
if any(i["id"] == "CG621" for i in items):
    raise SystemExit("CG621 이미 존재 — 중복 등록 금지")
items.append(ITEM)
d["updated_at"] = NOW
d["updated"] = NOW
tmp = PATH + ".tmp"
with open(tmp, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False, indent=2)
    f.write("\n")
os.replace(tmp, PATH)
print("registered CG621 — items", len(items))
