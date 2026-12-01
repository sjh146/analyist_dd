import json
import shutil
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
now = datetime.now(KST).replace(microsecond=0).isoformat()
P = "docs/QUANT_MODEL_BACKLOG.json"
shutil.copy(P, P + ".bak_cg619_620")
d = json.load(open(P))
items = d["items"]
by_id = {i.get("id"): i for i in items}

cg182 = by_id["CG182"]
cg182["status"] = "pending"
cg182["priority"] = 1
cg182["updated_at"] = now
cg182["not_before"] = now
cg182["est_minutes"] = 15
cg182["metric"] = "wf_sweep_summary"
cg182["summary_out"] = "/app/reports/overnight/cg182_wf_summary.json"
cg182["arm"] = "CG182_momdrop_h5 (core48 − momentum_op/momentum_ni/momentum_3_12m)"
cg182["counterfactual"] = "CG182_ctl_h5 (같은 런·같은 행·core48 전부 포함) — 지금까지의 '게이트 OFF 대조군'과 다르다: 두 arm 차이는 exclude_names 3개뿐이다"
cg182["command"] = ("docker exec stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=2 timeout 3600 "
                    "python -u scripts/wf_label_sweep.py --panel /app/app/models/wf/panel_prod200_v6o_mho.npz "
                    "--days 420 --folds 5 --seeds 5 --only CG182_ctl_h5,CG182_momdrop_h5 "
                    "--out /app/reports/overnight/cg182_wf.jsonl "
                    "--summary-out /app/reports/overnight/cg182_wf_summary.json'")
cg182["success"] = ("사전 등록(2026-12-01 18:0x 확정, 변경 금지): ① 짝 Δ(CG182_momdrop_h5 − CG182_ctl_h5) "
                    "폴드평균 ≥ +0.02 & 양(+) 폴드 ≥ 4/5 → '모멘텀 3종 제거' 신호(다음은 같은 런 체결가능 순기대, "
                    "승격 아님) ② 0 ≤ Δ < +0.02 → 노이즈로 기록하고 비정상성 축 종결 ③ Δ < 0 → 음의 기여 종결 "
                    "④ rc≠0·요약 미갱신 → 실행실패(노이즈 아님).")
cg182["setup_needed"] = ("없음(2026-12-01 18:0x 해소): 잔여 선행이던 '패널이 2026-09-23 에서 끝난다'가 "
                         "panel_prod200_v6o_mho.npz(61,640행·226피처·2025-08-04~2026-11-17·open 포함)로 해결됐고, "
                         "3개 제외 피처(momentum_op·momentum_ni·momentum_3_12m)의 패널 내 존재를 실측 확인했다. "
                         "config 자체점검은 2026-11-09 6/6 PASS 그대로 유효(코드 무변경).")
cg182["note"] = ((cg182.get("note") or "") +
                 f" | {now} 엔지니어: 신선 패널(v6o_mho) 배선으로 pending 승격. 런 규모 2 config×5폴드×5시드=50 cell "
                 "(CG618 실측 6.8s/cell → ≈6분, est 15분). ⚠ 대조군은 게이트 OFF 풀이 아니라 같은 core48 의 ctl arm 이다.")

cg619 = {
    "id": "CG619", "kind": "diagnostic", "owner": "engineer", "affects_model": False,
    "status": "done", "priority": 1, "created_at": now, "updated_at": now,
    "title": "[진단·배포정합] 배포 챔피언 게인의 45.56%가 '날짜 내 상수(시장레벨)' 피처다 — 전방 daily AUC 0.5058 과 정합",
    "hypothesis": ("전방 성적표가 pooled AUC 0.5466 vs 날짜내 daily AUC 0.5058 로 갈리는데(23날짜), 배포 챔피언의 "
                   "gain 구조가 그 원인인지 확인: 날짜 내에서 종목 간 값이 같은 피처는 그날 순위를 바꿀 수 없다."),
    "command": ("docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/cg_diag_marketlevel_share.py' ; "
                "docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/cg_diag_daily_auc.py "
                "--preds reports/overnight/cg614_preds.jsonl --ref TR_rank_h5'"),
    "result": {
        "verdict": "확인 — 게인 45.6%가 날짜내 상수, top20 중 19개가 시장레벨",
        "detail": ("panel_prod200_v6o(221피처)에서 날짜내 상수 비율 ≥0.9 인 피처 52개 · 챔피언 gain 중 이들 비중 "
                   "**45.56%** · 상위 20 피처 중 19개가 시장레벨(fx_usd_krw 4.83 · basis_change_5d 4.37 · "
                   "futures_premium 3.90 · ppi_yoy 3.80 · fx_change_1m 3.56 · economic_event_impact 2.85 …). "
                   "공매도 계열 gain 비중 1.20%(short_selling_ratio 0.718 · short_medium_term_momentum 0.481 · "
                   "short_interest_ratio 0.000) — 원천 붕괴(×0.055)의 모델 영향은 이 크기로 유계. "
                   "스윕 경로는 오염 없음: 같은 덤프 날짜내 재채점 시 pooled 대비 차 ≤0.006(cg614 255날짜 "
                   "LS_quant 0.5482/0.5468 · CG614_rank_q20 0.5695/0.5681). 즉 '재학습 arm 0.55'는 진짜 날짜내 "
                   "능력이고, 전방 0.5058 은 배포 모델 특유의 현상이다."),
    },
    "metric": "diagnostic", "est_minutes": 3,
    "note": (f"{now} 엔지니어 자율(장외 틱·실행가능 pending 0건). 신규 스크립트 2개(scripts/cg_diag_marketlevel_share.py · "
             "scripts/cg_diag_daily_auc.py). 함의: ① 'AUC 0.55' 인용 시 daily/pooled 병기 의무 ② 배포 모델의 "
             "날짜내 능력은 0.506 이므로 전방 '엣지' 서사는 날짜 간(시장) 효과다. 승격 아님(진단)."),
}
items.append(cg619)

cg620 = {
    "id": "CG620", "kind": "experiment", "owner": "engineer", "affects_model": False,
    "status": "done", "priority": 2, "created_at": now, "updated_at": now,
    "title": "[모델 축·재활용] 챔피언 게인의 45.6%를 쓰는 시장레벨 피처를 '지수·테마 다음날 방향'에 쓰면 AUC 0.60 을 넘는가",
    "hypothesis": ("시장레벨 피처는 횡단면 종목선별에서는 구조적으로 쓸모가 없지만(날짜 내 상수), 지수/테마 방향 "
                   "예측에서는 정당한 입력이다. 데이터는 있다(index_daily 465일×2 · theme_index_daily 20테마×932일 · "
                   "macro 358일 · 시장 breadth 358일)."),
    "arm": "index_direction_xgb(다음날 종가방향) / theme20_direction_xgb",
    "counterfactual": "같은 파이프라인 라벨 순열 널(파이프라인 잡음 바닥) + 테크니컬만 arm",
    "command": ("docker exec -e PGPW=... stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=2 python -u "
                "scripts/cg620_market_timing_probe.py --out reports/overnight/cg620_market_timing_v2.json'"),
    "success": ("사전 등록(실행 전 확정): 확장창 5폴드(날짜 단위) 평균 AUC ≥ 0.60 & 폴드 4/5 > 0.55 → 신호. "
                "둘 다 < 0.55 → 축 종결. 0.55~0.60 = 약신호(기록만)."),
    "result": {
        "verdict": "노이즈 — 축 종결(그리고 v1 의 0.63 은 폴드 누수였다)",
        "detail": ("수리판(전역 날짜정렬·날짜단위 폴드·학습구간 중앙값 대체): 지수 다음날 방향 0.5144±0.0953"
                   "(폴드 0.6896/0.5230/0.4906/0.4600/0.4090 · 1/5 >0.55 · pooled 0.5289 · n808/404일), "
                   "라벨 순열 널 0.4958±0.0764. 테크니컬만 0.5254±0.0493 인데 **그 널이 0.5286** → 파이프라인 "
                   "잡음이 신호보다 크다. 테마 20개 방향 0.4982±0.0242(0/5 · daily 0.490~0.537 · n18,640/932일), "
                   "널 0.4988. v1(2026-12-01 17:4x)은 0.6318±0.0295(5/5)였으나 데이터셋을 (code,date) 순으로 쌓아 "
                   "폴드가 날짜를 가로질러 잘린 누수였다(fold4·5 테스트=KOSDAQ 2025년, 학습에 같은 날짜 KOSPI 포함)."),
    },
    "metric": "diagnostic_auc", "est_minutes": 5,
    "note": (f"{now} 엔지니어 자율(장외 틱·규칙 4). 30분 만에 축 종결 — v1 수치를 '첫 0.60 돌파'로 보고할 뻔했고 "
             "라벨 순열 널이 잡았다. 교훈을 references/lessons-2026-11b.md 에 기록. 승격 아님."),
}
items.append(cg620)

d["updated_at"] = now
d["updated"] = now
json.dump(d, open(P, "w"), ensure_ascii=False, indent=2)
print("items:", len(items))
print("CG182:", by_id["CG182"]["status"], by_id["CG182"].get("est_minutes"))
