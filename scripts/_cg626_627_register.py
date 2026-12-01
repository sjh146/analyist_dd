import json, datetime

PATH = "/home/jhshi/analyist_dd/docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(PATH, encoding="utf-8"))
now = datetime.datetime.now().astimezone().replace(microsecond=0).isoformat()
ids = {i["id"] for i in b["items"]}

cg626 = {
  "id": "CG626",
  "kind": "ops-fix",
  "owner": "engineer",
  "affects_model": True,
  "status": "done",
  "priority": 1,
  "created_at": now,
  "updated_at": now,
  "title": "[발행경로·수리] 서비스 주간 재학습이 서빙 모델을 바꾸고 champion/ 을 덮어쓴다 — 승격 게이트 우회 + 60시간 예측 공백",
  "hypothesis": "stock_xgboost_ml 의 주간 재학습(schedule.every(7).days → train_model)이 ① self.model(서빙 인스턴스)을 직접 학습해 예측 점수를 조용히 바꾸고 ② 끝나면 champion/xgboost_model.pkl 을 통째로 저장해 champion_promote 게이트를 우회하며 ③ 단일 스레드 스케줄 루프를 붙잡아 일일 예측 잡을 굶긴다.",
  "arm": "수리 후: 별도 인스턴스로 학습 + champion 존재 시 cand_service_<ts>/ 로 저장 + 데몬 스레드 실행",
  "counterfactual": "수리 전(2026-12-01 20:00 KST 실행분): full universe 3985종목 × 226일 = 899,693 페어를 3.9 pair/s 로 빌드 → ETA 3,404분(약 57시간), 그 동안 19:00 UTC(04:00 KST) 예측 잡 미실행",
  "command": "docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/_cg626_retrain_guard_check.py'",
  "success": "3/3 PASS — ① 재학습이 서빙 인스턴스를 쓰지 않는다 ② champion 이 있으면 cand_service_<ts>/ 로 저장하고 champion 파일 바이트 불변 ③ champion 부재(부트스트랩)일 때만 champion 에 쓴다 ④ _launch_retrain 이 즉시 반환하고 'scheduled-retrain' 스레드에서 돈다",
  "evidence": "실측(2026-12-02 02:12-02:17 KST): 컨테이너 로그에서 20:00:52 KST 'Starting model training...' → 17:12 UTC(02:12 KST) 9.8% · 3.97 pair/s · ETA 3,404분. 같은 시각 load1 3.74(4코어). 수리 후 컨테이너 재기동 → load1 1.77 · champion sha256 7796874c…e552 불변(2026-10-01 이후) · 검사 3/3 PASS.",
  "expected": "게이트 우회 경로 제거 — 이후 재학습 산출물은 후보 디렉터리에만 쌓이고 champion 교체는 champion_promote --dry-run --require-expectancy 로만 가능",
  "cost": "15분",
  "note": "2026-12-02 02:1x 엔지니어 자율(야간 틱). 발견 경로: 신선도 틱의 load1 3.74 → 컨테이너 로그에 899,693 페어 빌드 확인. 부수 확인: 12-01 예측 3,170행이 전부 conf≤0.3748(전일 최대 0.724)로 압축 → 같은 시각 minute_close_bars 12-01 봉 0행. 압축 스냅샷은 ON CONFLICT DO NOTHING 때문에 04:00 KST 정규 실행이 덮어쓰지 못하므로 생성분 3,170행을 삭제했다(created_at ≥ 2026-12-01 17:14 UTC). 후속 검증 = CG627. | ⚠ 재학습 주기 7일·컨테이너 재기동 시 리셋 → 다음 재학습 예정 2026-12-08 이후(수리 코드로 백그라운드 실행)."
}

cg627 = {
  "id": "CG627",
  "kind": "audit",
  "owner": "engineer",
  "affects_model": False,
  "status": "pending",
  "priority": 1,
  "created_at": now,
  "updated_at": now,
  "not_before": "2026-12-02T04:20:00+09:00",
  "est_minutes": 3,
  "metric": "minute_cover",
  "summary_out": "/home/jhshi/analyist_dd/data/reports/cg627_snapshot_minute.json",
  "title": "[측정정합성·데이터] 12-01 예측 스냅샷이 압축됐다(최대 0.375 vs 전일 0.724) — 인트라데이 봉 0행이 원인인가",
  "hypothesis": "02:14 KST 재기동 직후 실행된 예측은 minute_close_bars 에 12-01 봉이 0행인 상태에서 인트라데이 피처를 전 종목 결측(0 대체)으로 먹어 점수 분포가 압축됐다(max 0.3748·평균 0.100 vs 전일 0.724·0.223). 04:00 KST 정규 잡도 같은 시각대면 같은 압축이 재현되어야 한다 — 재현되면 '예측 잡이 인트라데이 수집 완료 전에 돈다'는 구조 결함이고, 아니면 재기동 직후 1회성 결함이다.",
  "arm": "04:00 KST 정규 예측 스냅샷(신규 생성분) + 같은 날짜 분봉 커버리지",
  "counterfactual": "전일 스냅샷 11-30: 3,170행 · 평균 0.2231 · 최대 0.724 · conf≥0.55 117행 (분봉 245종목)",
  "command": "cd /home/jhshi/analyist_dd && python3 scripts/_cg627_snapshot_minute_check.py --date 2026-12-01 --baseline-date 2026-11-30 --out data/reports/cg627_snapshot_minute.json",
  "success": "① 스냅샷 n≥3000 ② max ≥ 0.6 이고 conf≥0.55 ≥ 30행이면 정상(재기동 1회성) ③ max < 0.5 면 압축 재현 → 인트라데이 결측 가설 채택, 예측 잡 시각을 분봉 수집(23:00~08:00) 이후로 옮기는 안을 승인 항목으로 올린다. ※ panel_cover_frac 는 전체 종목 대비(패널 교집합 아님) 참고값",
  "expected": "예측 스냅샷이 언제 건강한지 판정 → 필요 시 예측 시각 변경(발행 계약 = 승인 대상)",
  "cost": "3분",
  "note": "2026-12-02 02:5x 엔지니어 자율(CG626 후속). 12-01 시장은 평균 +0.81%·중앙 +0.33% 로 하락장이 아니어서 시장 요인으로 압축을 설명할 수 없다. 같은 시각 minute_close_bars 12-01 = 0행(수집 러너 02:0x 시작)."
}

added = []
for it in (cg626, cg627):
    if it["id"] not in ids:
        b["items"].append(it)
        added.append(it["id"])

b["updated_at"] = now
b["updated"] = now
json.dump(b, open(PATH, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("added", added, "total", len(b["items"]))
