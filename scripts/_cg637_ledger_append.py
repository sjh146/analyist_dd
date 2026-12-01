import json
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
entry = {
    "ts": datetime.now(KST).replace(microsecond=0).isoformat(),
    "id": "CG637",
    "title": "라이브 발행 점수 vs 오프라인 재계산 순위상관 검증 (계측기)",
    "rc": 0,
    "elapsed_min": 6,
    "metric": "live_vs_replay",
    "parsed": {
        "date": "2026-11-27",
        "n_stocks": 60,
        "replay": {"mean": 0.0939, "p50": 0.0695, "max": 0.3222},
        "live": {"mean": 0.2088, "p50": 0.1933, "max": 0.5325},
        "mean_ratio": 0.4499,
        "pearson": -0.0148,
        "spearman": -0.06,
        "top10_overlap": "4/10",
        "replay_date_sensitivity": 0.7697,
        "live_date_stability": 0.488,
    },
    "verdict": "계측기 무효 — 재계산이 라이브 점수를 재현하지 못한다(ρ −0.06)",
    "detail": "같은 날짜·같은 60종목·같은 champion pkl. 배율 0.45. 두 계열 모두 날짜 변화에 반응하므로 구조 차이. 발행시점 피처 스냅샷 부재로 원인 분리 불가(CG638 승인 대상).",
}
with open("/home/jhshi/analyist_dd/data/reports/model_engineer_ledger.jsonl", "a", encoding="utf-8") as f:
    f.write(json.dumps(entry, ensure_ascii=False) + "\n")
print("ledger appended")
