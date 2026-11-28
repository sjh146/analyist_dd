import json
import datetime

path = "data/reports/model_engineer_ledger.jsonl"
now = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
recs = [
    {
        "ts": now, "id": "CG561",
        "title": "[측정정합성·신규] 머니 지표가 전부 '분수주' 가정 — 자본 24.7만원 계좌는 정수주만 산다(top-k 순기대 vs 계좌 수익률)",
        "rc": 0, "elapsed_min": 3.0, "log": "",
        "metric": "capital_topk_account_return",
        "parsed": {
            "n_sessions": 279, "date_range": ["2025-09-12", "2026-11-06"],
            "fee_roundtrip_pct": 0.3, "k": 4, "pick_price_median_krw": 64100.0,
            "fractional": {"avg_pct": 0.1491, "t": 0.96, "halves": [0.2784, 0.0207]},
            "capital_250k": {"avg_pct": 0.0469, "t": 0.55, "delta_vs_fractional": -0.1022,
                             "slots_filled": 0.493, "deployed": 0.414,
                             "sessions_with_unaffordable_pct": 94.6, "halves": [0.1845, -0.0897]},
            "capital_1m": {"delta_vs_fractional": -0.0011},
            "capital_10m": {"delta_vs_fractional": -0.0038},
            "evidence": "data/reports/overnight/cg561_capital_sim.json",
        },
        "verdict": "측정완료",
        "detail": ("자본 25만원·k=4 슬롯 6.25만원 < top-k 진입가 중앙값 6.41만원 → 슬롯 절반만 충전, 미매수 세션 94.6%. "
                   "계좌 수익률 +0.047%/세션으로 분수주 값(+0.149)의 1/3, 뒤 절반 −0.090 으로 부호 반전. "
                   "100만원 이상에서 Δ≈0 → 소액 자본 특이 현상. 기존 머니 지표는 '계좌 수익률'이 아니다."),
        "reported": True,
    },
    {
        "ts": now, "id": "CG562",
        "title": "[자본 제약] 25만원 계좌 k 격자(1,2,3,4,6,8,10) 계좌 수익률 — 슬롯 예산↔종목가격 정합",
        "rc": 0, "elapsed_min": 7.0, "log": "",
        "metric": "capital_topk_account_return",
        "parsed": {
            "capital": 250000,
            "by_k": {"1": [0.1074, 0.1316], "2": [0.0651, 0.1824], "3": [0.0992, 0.2075],
                     "4": [0.0469, 0.1491], "6": [0.0187, 0.0728], "8": [0.0507, 0.0942],
                     "10": [0.0531, 0.0856]},
            "by_k_fields": "[계좌 %/세션, 분수주 %p/세션] — 전 k t<1.4, 뒤 절반 전부 음",
            "evidence": "data/reports/overnight/cg562_cap25_k{1,2,3,6,8,10}.json + cg561_capital_sim.json(k=4)",
        },
        "verdict": "노이즈",
        "detail": ("계좌 수익률 k1 +0.107 · k2 +0.065 · k3 +0.099 · k4 +0.047 · k6 +0.019 · k8 +0.051 · k10 +0.053 "
                   "(분수주 0.073~0.208). 전 k t<1.4·앞/뒤 뒤 절반 전부 음 → 사전문턱(t≥2·both+) 미달. "
                   "k 를 키우면 슬롯 충전율 0.71→0.26 로 투입이 줄어 개선 없음."),
        "reported": True,
    },
    {
        "ts": now, "id": "CG563",
        "title": "[자본 제약·배포규칙] 1주도 못 사는 종목을 건너뛰고 차순위로 슬롯 충전(자본 인지 재배정) — 25만원 drag 가 사라지는가",
        "rc": 0, "elapsed_min": 7.0, "log": "",
        "metric": "capital_topk_account_return",
        "parsed": {
            "capital": 250000, "backfill": True,
            "by_k": {"2": [0.1950, 0.0126, [0.3078, 0.0830], 1.22],
                     "3": [0.1749, -0.0326, [0.3226, 0.0284], 1.18],
                     "4": [0.0689, -0.0802, [0.3080, -0.1685], 0.50],
                     "6": [0.1544, 0.0816, [0.4581, -0.1471], 1.26]},
            "by_k_fields": "[계좌 %/세션, Δ vs 분수주, [앞, 뒤], t]",
            "evidence": "data/reports/overnight/cg563_bf_k{2,3,4,6}.json",
        },
        "verdict": "노이즈",
        "detail": ("재배정으로 drag 소멸 확인: k2 무재배정 +0.065 → 재배정 +0.195(Δ vs 분수주 +0.013) · k6 +0.019 → +0.154(Δ +0.082). "
                   "그러나 전 k t<1.3, k4/k6 뒤 절반 음 → 엣지 자체는 여전히 미확인. "
                   "결론: 자본 제약은 측정 결함이 아니라 배포 제약이었고 규칙(재배정)으로 복원된다 — 승격 근거 아님."),
        "reported": True,
    },
]
with open(path, "a", encoding="utf-8") as f:
    for r in recs:
        f.write(json.dumps(r, ensure_ascii=False) + "\n")
print("appended", len(recs), "records")
