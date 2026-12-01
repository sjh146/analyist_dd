import json
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
now = datetime.now(KST).replace(microsecond=0).isoformat()
rec = {
    "ts": now, "id": "CG182", "correction_of": "2026-12-01T17:27:48+09:00",
    "title": "[정정] CG182 판정은 '노이즈'가 아니라 '판정불가(no-op A/B)'",
    "rc": "0", "elapsed_min": "8.5", "log": "data/reports/me_cycle/logs/me_cycle_CG182_20261201-171918.log",
    "metric": "wf_sweep_summary", "verdict": "판정불가(실험설계 무효) — 폴드 Δ 전부 +0.0000",
    "detail": ("CG182_ctl_h5 와 CG182_momdrop_h5 의 폴드별 ens_pooled_auc 가 5/5 완전 동일(0.5222/0.5303/0.5244/0.5400/0.5656) "
               "이고 선별 피처 집합도 동일 — 제외한 3종(momentum_op·momentum_ni·momentum_3_12m)이 top30 선별에 한 번도 "
               "들어가지 않아 arm 이 no-op 였다. 같은 질문을 선별 멤버 기준으로 다시 잰 CG182b 는 Δ+0.0044(양폴드 5/5, 문턱 미달)."),
    "reported": "True", "reported_at": now,
}
with open("data/reports/model_engineer_ledger.jsonl", "a") as fh:
    fh.write(json.dumps(rec, ensure_ascii=False) + "\n")
print("appended")
