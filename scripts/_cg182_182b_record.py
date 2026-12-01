import json
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
now = datetime.now(KST).replace(microsecond=0).isoformat()
P = "docs/QUANT_MODEL_BACKLOG.json"
d = json.load(open(P))
items = d["items"]
by_id = {i.get("id"): i for i in items}

cg182 = by_id["CG182"]
cg182["status"] = "done"
cg182["updated_at"] = now
cg182["result"] = {
    "verdict": "판정불가(arm 이 기계적으로 동일) — 제외 3종이 top30 선별에 한 번도 들어가지 않았다",
    "detail": ("같은 런·같은 패널(panel_prod200_v6o_mho 200종목·314날짜·5폴드): CG182_ctl_h5 0.5351±0.0147"
               "(daily 0.5357) vs CG182_momdrop_h5 0.5351±0.0147(daily 0.5357) → **폴드별 Δ 전부 +0.0000** "
               "(5/5 동일)·선별 피처 집합도 폴드마다 완전 일치. 이유: select=top30 이 폴드별 중요도로 30개를 "
               "고르는데 momentum_op·momentum_ni·momentum_3_12m 은 어느 폴드에서도 선별에 들지 않았다 → "
               "제거 arm 이 no-op. 선별에 실제로 들어가는 모멘텀 계열은 kalman_momentum_1d/5d·"
               "momentum_1m_reverse·momentum_vs_volatility 등이다(후속 CG182b)."),
    "delta": 0.0, "fold_win": "0/5(전부 0)", "elapsed_min": 8.3,
    "log": "data/reports/me_cycle/logs/me_cycle_CG182_20261201-171918.log",
    "summary": "/app/reports/overnight/cg182_wf_summary.json",
}
cg182["note"] = ((cg182.get("note") or "") +
                 f" | {now} 엔지니어 판정: 실행 rc=0·8.3분(2 config×5폴드×5시드=50 cell). arm 차이가 선별 단계에서 "
                 "소거돼 A/B 가 성립하지 않았다 — 'top30 선별' 축에서는 제외 목록이 선별 결과와 교집합이 있어야 "
                 "실험이 된다. 같은 결론을 선별 멤버 기준으로 다시 잰 것이 CG182b.")

cg182b = {
    "id": "CG182b", "kind": "experiment", "owner": "engineer", "affects_model": False,
    "status": "done", "priority": 1, "created_at": now, "updated_at": now,
    "title": "[비정상성·후속] 선별에 실제로 들어가는 모멘텀 계열 8종을 제거하면 OOS AUC 가 오르는가 (CG182 가 no-op 였던 것의 재측정)",
    "hypothesis": ("CG182 실측(2026-12-01 17:27): top30 선별에서 momentum_op/ni/3_12m 은 한 번도 선택되지 않아 "
                   "제거 arm 이 무효였다. 반면 매 폴드 선택되는 모멘텀 계열(kalman_momentum_1d/5d·"
                   "momentum_1m_reverse·momentum_vs_volatility·relative_strength 등)이 최근 국면(모멘텀 부호 반전)에서 "
                   "역방향으로 작동한다면, 이들을 제거한 arm 이 ctl 보다 높아야 한다."),
    "arm": "CG182b_momfam_h5 (core48 − 모멘텀 계열 8종, top30 선별)",
    "counterfactual": "CG182_ctl_h5 (같은 런·같은 행·같은 폴드·제거 없음)",
    "command": ("docker exec stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=2 timeout 2400 python -u "
                "scripts/wf_label_sweep.py --panel /app/app/models/wf/panel_prod200_v6o_mho.npz --days 420 "
                "--folds 5 --seeds 5 --only CG182_ctl_h5,CG182b_momfam_h5 "
                "--out /app/reports/overnight/cg182b_wf.jsonl "
                "--summary-out /app/reports/overnight/cg182b_wf_summary.json'"),
    "success": ("사전 등록(2026-12-01 17:29, 실행 전): 짝 Δ(momfam − ctl) 폴드평균 ≥ +0.02 & 양(+) 4/5 → 신호(다음은 "
                "같은 런 체결가능 순기대). 0~+0.02 → 노이즈로 기록하고 비정상성/모멘텀 축 종결. <0 → 음의 기여 종결."),
    "result": {
        "verdict": "노이즈 — 방향은 5/5 일관되나 문턱(+0.02)의 1/4 크기",
        "detail": ("같은 런: CG182_ctl_h5 0.5351±0.0147(daily 0.5357) vs CG182b_momfam_h5 0.5398±0.0184"
                   "(daily 0.5403) → 짝 Δ **+0.0044, 양(+) 5/5 폴드**(+0.0035/+0.0030/+0.0015/+0.0012/+0.0130). "
                   "최대 기여는 fold5(2026-08-21~11-05, 최근 국면) +0.0130. 두 arm 모두 등록 기준선 0.5406 및 "
                   "LS_quant_q30_h5(같은 패널 0.5481)보다 낮다 — core48 top30 경로 자체가 173피처 챔피언보다 약하다. "
                   "폴드 std 0.0147~0.0184 대비 Δ+0.0044 는 노이즈 범위."),
        "delta": 0.0044, "fold_win": "5/5", "elapsed_min": 6.0,
        "summary": "/app/reports/overnight/cg182b_wf_summary.json",
    },
    "metric": "wf_sweep_summary", "est_minutes": 15,
    "note": (f"{now} 엔지니어 자율(CG182 판정 직후, 장외 틱). 코드 변경: scripts/wf_label_sweep.py CONFIGS 에 "
             "CG182b_momfam_h5 추가(제외 8종, 전부 패널 존재 확인). 판정은 사전등록 ②(0≤Δ<0.02 → 노이즈) 적용. "
             "돈 지표는 돌리지 않았다 — 문턱 미달이라 사전등록상 승격 후속 대상이 아니다(필요하면 CG182c 로 분리)."),
}
items.append(cg182b)
d["updated_at"] = now
d["updated"] = now
json.dump(d, open(P, "w"), ensure_ascii=False, indent=2)

with open("data/reports/model_engineer_ledger.jsonl", "a") as fh:
    fh.write(json.dumps({
        "ts": now, "id": "CG619",
        "title": "[진단·배포정합] 배포 챔피언 게인의 45.56% 가 날짜 내 상수(시장레벨) 피처",
        "rc": "0", "elapsed_min": "3", "log": "scripts/cg_diag_marketlevel_share.py",
        "metric": "diagnostic", "verdict": "확인",
        "detail": ("52/221 피처가 날짜내 상수 · 챔피언 gain 중 45.56% · top20 중 19개 시장레벨 · "
                   "공매도 계열 gain 1.20% · 스윕 경로 pooled/daily 차 ≤0.006(계측기 무오염)"),
        "reported": "True", "reported_at": now}, ensure_ascii=False) + "\n")
    fh.write(json.dumps({
        "ts": now, "id": "CG620",
        "title": "[모델 축·재활용] 시장레벨 피처를 지수·테마 방향 예측에 쓰면 AUC 0.60 을 넘는가",
        "rc": "0", "elapsed_min": "30", "log": "scripts/cg620_market_timing_probe.py",
        "metric": "diagnostic_auc", "verdict": "노이즈",
        "detail": ("지수 방향 0.5144±0.0953(널 0.4958) · 테마 0.4982(널 0.4988) · 테크만 널 0.5286 > 실제 0.5254. "
                   "v1 0.6318 은 (code,date) 정렬로 폴드가 날짜를 가로지른 누수 — 날짜단위 폴드+라벨순열 널로 교정"),
        "reported": "True", "reported_at": now}, ensure_ascii=False) + "\n")
print("ok", len(items))
