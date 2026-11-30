import json, io

P = '/home/jhshi/analyist_dd/docs/QUANT_MODEL_BACKLOG.json'
b = json.load(open(P, encoding='utf-8'))
items = b['items'] if isinstance(b, dict) else b

if any(i.get('id') == 'CG602' for i in items):
    print('CG602 already exists — 중단(중복 등록 방지)')
    raise SystemExit(0)

item = {
    "id": "CG602",
    "kind": "experiment",
    "owner": "engineer",
    "priority": 1,
    "status": "pending",
    "affects_model": True,
    "arm": "CG602_wd_h20",
    "metric": "baseline_protocol_gap",
    "summary_out": "services/xgboost-ml/reports/overnight/cg602_wf_summary.json",
    "title": "[표본 가중 재판정] 학습 표본 시간 감쇠(hl=20·10거래일)가 다중폴드 OOS AUC 를 +0.02 올리는가 — 패널이 11-17 까지 확장돼 '국면 반전 구간'이 처음으로 평가 폴드 안에 들어왔다",
    "hypothesis": "CG23(hl60)은 Δ−0.0003 노이즈였지만 그때 패널은 2026-09-23 에서 끝나 10~11월 국면(momentum_op IC +0.092 → −0.146, CG181)이 평가 창에 없었다. 현 패널(panel_prod200_v6o_mho, 2025-08-04~2026-11-17, 200종목·226피처)은 반전 구간을 포함한다. 학습 행을 최근 국면에 집중(0.5^(경과거래일/hl))시키면, 과거 국면의 부호에 의존해 만들어진 트리 분기가 최근 폴드를 악화시키는 문제를 줄일 수 있다.",
    "command": "docker exec stock_xgboost_ml sh -c \"cd /app && OMP_NUM_THREADS=4 timeout 3900 python -u scripts/wf_label_sweep.py --panel /app/app/models/wf/panel_prod200_v6o_mho.npz --folds 5 --seeds 5 --only LS_quant_q30_h5,CG602_wu,CG602_wd_h20,CG602_wd_h10 --dump-preds /app/reports/overnight/cg602_preds.jsonl --out /app/reports/overnight/cg602_wf.jsonl --summary-out /app/reports/overnight/cg602_wf_summary.json\"",
    "counterfactual": "같은 런·같은 패널·같은 폴드/시드의 LS_quant_q30_h5(가중 없음) + CG602_wu(균등 가중 = 배관 통제, Δ≈0 이어야 귀속이 성립). 스모크 실측(2폴드×1시드, 2026-11-30 23:1x): LS_quant_q30_h5 0.5497±0.0063 · CG602_wu 0.5497(Δ0.0000 → 배관 통제 통과) · h20 0.5457(Δ−0.0040) · h10 0.5426(Δ−0.0071) — 판정 아님(동작·arm 구분 확인용).",
    "success": "사전 등록(변경 금지): ① 짝 Δ(h20−대조) 폴드평균 ≥ +0.02 & 양(+) 폴드 ≥ 4/5 → 신호(다음은 같은 덤프의 체결가능 순기대, 승격 아님) ② 둘 다 < +0.02 → '노이즈'로 쓰고 **표본 가중 축 최종 종결**(hl 방향 단조 악화면 '정보 손실'로 명기) ③ rc≠0·판정불가 → 실행실패(노이즈 아님) ④ 부호가 h10/h20 에서 단조가 아니면 노이즈로 쓴다.",
    "expected": "AUC 축의 남은 조정 레버 중 유일하게 미측정인 '시간 축'을 닫거나 연다. 신호면 다음 단계는 라벨·유니버스 교차 재측정이고, 노이즈면 조정 축 전체(변환·HP·유니버스·라벨·가중)가 상한 +0.011 로 닫힌다는 증거가 완성된다.",
    "cost": "4 arm × 5폴드 × 5시드 ≈ 22분(CG601 실측 2 arm 11.0분)",
    "est_minutes": 25,
    "timeout_note": "컨테이너 timeout 3900s = est 1500s × 2.6 (경쟁 구간 20배 지연 감안, 15:30 장전 종료 목표)",
    "created_at": "2026-11-30T23:15:00+09:00",
    "note": "2026-11-30 23:1x 엔지니어 자율(장외 틱 · 실행가능 pending 0건 · 규칙 4 · CG601 국면블록 축 종결 후속). 코드 변경 = CONFIGS 3개 추가뿐(make_weights 기존 경로, 신규 로직 0). 자체검증: 스모크 4-arm 실행 rc=0 — 균등가중 arm 이 대조군과 비트 동일(Δ0.0000)이고 hl20/hl10 가 서로 다른 예측을 냄(가중 min 0.1198 max 3.4536 / min 0.0079 max 6.5692) → 가중이 실제 학습에 도달함을 확인(죽은 arm 사고 CG182 방지)."
}

items.append(item)
json.dump(b, open(P, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)
print('CG602 등록 완료 · 총 항목', len(items))
