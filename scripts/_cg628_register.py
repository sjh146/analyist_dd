import json, datetime
PATH = "/home/jhshi/analyist_dd/docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(PATH, encoding="utf-8"))
now = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()
ids = {i["id"] for i in b["items"]}
item = {
  "id": "CG628",
  "kind": "protocol",
  "owner": "engineer",
  "affects_model": True,
  "status": "backlog",
  "priority": 2,
  "created_at": now,
  "updated_at": now,
  "title": "[프로토콜] 서비스 주간 재학습이 3,985종목·226일·899,693페어를 단일 분할로 60시간 학습한다 — 거래일 CPU 잠식 + 검증 없는 모델",
  "hypothesis": "CG626 으로 게이트 우회와 스케줄러 블로킹은 막았지만, 재학습 자체는 여전히 ① 전 시장 3,985종목 ② 단일 train/val 분할 ③ 약 57~60시간 소요다. 백그라운드로 돌아도 거래일 09:00~15:30 에 4코어를 계속 먹고, 산출물은 다중폴드 OOS·순기대 검증이 없어 어떤 판정에도 쓸 수 없다.",
  "arm": "재학습 비활성(서비스는 추론 전용) + 재학습은 champion_promote 후보 파이프라인(wf_wave/wf_label_sweep)에서만",
  "counterfactual": "현행: schedule.every(7).days → 3,985종목×226일(899,693페어) × 3.97 pair/s = 3,404분 · 단일 분할 auc 1개",
  "command": "(미착수) services/xgboost-ml/app/main.py 의 주간 재학습 스케줄을 env 플래그(ML_SERVICE_RETRAIN=off 기본)로 분리하고, 재학습은 scripts/wf_* 후보 파이프라인으로 이관",
  "success": "① 서비스 프로세스가 거래일 장중 CPU 를 30% 이상 쓰지 않는다 ② 재학습 산출물이 champion_promote 후보 규격(다중폴드 robust_oos)을 만족 ③ 기존 추론 경로 비트 동일(예측 재현 회귀 PASS)",
  "expected": "장중 CPU 경합 제거 + 검증 없는 모델이 후보로 남는 경로 자체를 없앤다",
  "cost": "60분",
  "note": "2026-12-02 02:3x 엔지니어 자율(CG626 후속). 지금은 다음 재학습이 2026-12-08 이후로 밀려 있어 급하지 않다(재기동으로 타이머 리셋). 그 전까지 env 플래그만 넣어두면 된다 — 플래그 기본 OFF 는 발행 계약 무변경."
}
if item["id"] not in ids:
    b["items"].append(item)
b["updated_at"] = now
b["updated"] = now
json.dump(b, open(PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("ok", len(b["items"]))
