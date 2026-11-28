import json
import datetime

p = "docs/QUANT_MODEL_BACKLOG.json"
d = json.load(open(p, encoding="utf-8"))
ids = {i["id"] for i in d["items"]}

BASE = ("docker exec stock_xgboost_ml sh -c 'cd /app && export PYTHONPATH=/app && "
        "timeout 900 python -u scripts/capital_topk_sim.py "
        "--arm-jsonl /app/reports/overnight/cg534_po.jsonl --arm-tag LBL_overnight_h1 "
        "--k {k} --min-value 5e9 --exit next_open --entry close --horizon 1 "
        "--fee-buy 0.0005 --fee-sell 0.0005 --tax-sell 0.002 --capitals 250000{bf} "
        "--json-out /app/reports/overnight/{out}.json'")

new = []

new.append({
    "id": "CG561",
    "title": "[측정정합성·신규] 머니 지표가 전부 '분수주' 가정이었다 — 자본 24.7만원 계좌는 정수주만 살 수 있다(슬롯 예산 6.2만원). top-k 순기대와 계좌 수익률의 격차 실측",
    "kind": "measurement", "owner": "engineer", "priority": 1, "affects_model": False,
    "arm": "LBL_overnight_h1", "metric": "capital_topk_account_return",
    "summary_out": "reports/overnight/cg561_capital_sim.json", "est_minutes": 4,
    "command": BASE.format(k=4, bf="", out="cg561_capital_sim"),
    "counterfactual": "분수주 동일비중(top-k %p 평균) = 지금까지 모든 머니 지표의 가정(cg534_po 덤프 · 279세션 2025-09-12~2026-11-06 · 왕복 0.30%p)",
    "success": "측정 과제(문턱 없음): 자본 {250k,1M,10M,100M}에서 ① 계좌 수익률 %/세션 ② 슬롯 충전율 ③ 미매수 세션 비율 ④ 분수주 대비 Δ 를 기록. |Δ|>0.05%p 이면 기존 머니 지표는 '계좌 수익률'이 아니라고 기록한다.",
    "status": "done",
    "note": ("실측 2026-11-29 05:2x: 분수주 +0.1491%p/세션(t 0.96·앞/뒤 +0.278/+0.021) → 자본 25만원 계좌 "
             "+0.0469%/세션(t 0.55·앞/뒤 +0.185/−0.090)·Δ −0.1022%p·슬롯 충전 0.493·**미매수 세션 94.6%**·투입 41.4%. "
             "100만원 Δ −0.0011 · 1000만원 Δ −0.0038 → 격차는 소액 자본 특이(슬롯 예산 < 고가주 1주). "
             "top-k 진입가 중앙값 64,100원 > 25만원/k. 도구 scripts/capital_topk_sim.py(신규)."),
})

new.append({
    "id": "CG562",
    "title": "[자본 제약] 25만원 계좌에서 k 격자(1,2,3,4,6,8,10)가 계좌 수익률을 살리는가 — 슬롯 예산↔종목가격 정합의 최적 k",
    "kind": "experiment", "owner": "engineer", "priority": 1, "affects_model": False,
    "arm": "LBL_overnight_h1", "metric": "capital_topk_account_return",
    "summary_out": "reports/overnight/cg562_cap25_k2.json", "est_minutes": 8,
    "command": ("docker exec stock_xgboost_ml sh -c 'cd /app && export PYTHONPATH=/app && for K in 1 2 3 4 6 8 10; do "
                "timeout 600 python -u scripts/capital_topk_sim.py --arm-jsonl /app/reports/overnight/cg534_po.jsonl "
                "--arm-tag LBL_overnight_h1 --k $K --min-value 5e9 --exit next_open --entry close --horizon 1 "
                "--fee-buy 0.0005 --fee-sell 0.0005 --tax-sell 0.002 --capitals 250000 "
                "--json-out /app/reports/overnight/cg562_cap25_k$K.json; done'"),
    "counterfactual": "같은 런 분수주 값(CG561/CG544 계열) — 자본 제약을 끈 값",
    "success": "사전등록: 계좌 수익률 >0 & 앞/뒤 절반 both>0 & t≥2 인 k 가 하나라도 있으면 '자본 제약 하 배포 가능 k 존재'(승격 아님). 전 k 가 t<2 면 축 종결.",
    "status": "done",
    "note": ("실측 2026-11-29 05:3x(계좌 수익률 %/세션, 괄호=분수주): k1 +0.107(0.132) · k2 +0.065(0.182) · "
             "k3 +0.099(0.208) · k4 +0.047(0.149) · k6 +0.019(0.073) · k8 +0.051(0.094) · k10 +0.053(0.086). "
             "전 k t<1.4, **뒤 절반 전부 음(−0.02~−0.13)** → 사전문턱 미달 = 노이즈. k 를 키우면 슬롯이 작아져 "
             "충전율이 0.71(k1)→0.26(k10)로 떨어져 오히려 투입이 줄어든다."),
})

new.append({
    "id": "CG563",
    "title": "[자본 제약·배포규칙] 1주도 못 사는 종목을 버리고 차순위로 슬롯을 채우면(자본 인지 재배정) 25만원 계좌의 drag 가 사라지는가",
    "kind": "experiment", "owner": "engineer", "priority": 1, "affects_model": False,
    "arm": "LBL_overnight_h1", "metric": "capital_topk_account_return",
    "summary_out": "reports/overnight/cg563_bf_k2.json", "est_minutes": 8,
    "command": ("docker exec stock_xgboost_ml sh -c 'cd /app && export PYTHONPATH=/app && for K in 2 3 4 6; do "
                "timeout 600 python -u scripts/capital_topk_sim.py --arm-jsonl /app/reports/overnight/cg534_po.jsonl "
                "--arm-tag LBL_overnight_h1 --k $K --min-value 5e9 --exit next_open --entry close --horizon 1 "
                "--fee-buy 0.0005 --fee-sell 0.0005 --tax-sell 0.002 --capitals 250000 --backfill "
                "--json-out /app/reports/overnight/cg563_bf_k$K.json; done'"),
    "counterfactual": "CG562 무재배정(미매수 슬롯을 현금으로 남김) — 같은 자본·같은 k",
    "success": "사전등록: 재배정 후 ① 분수주 대비 Δ ≥ −0.02%p(=drag 소멸) & ② 계좌 수익률 앞/뒤 both>0 & t≥2 → 배포규칙 후보. ① 만 충족하면 '측정 결함 아님, 엣지 부재'로 기록.",
    "status": "done",
    "note": ("실측 2026-11-29 05:4x: 재배정 후 계좌 수익률 k2 +0.195(Δ분수주 +0.013·앞/뒤 +0.308/+0.083·t 1.22) · "
             "k3 +0.175(Δ −0.033·+0.323/+0.028·t 1.18) · k4 +0.069(Δ −0.080·+0.308/−0.169·t 0.50) · k6 +0.154(Δ +0.082·"
             "+0.458/−0.147·t 1.26). → ① drag 소멸 확인(특히 k2: 무재배정 +0.065 → +0.195), ② t<2 = 엣지 미확인. "
             "즉 자본 제약은 **측정 결함이 아니라 배포 제약**이었고, 규칙(재배정)으로 대부분 복원된다."),
})

new.append({
    "id": "CG564",
    "title": "[측정정합성·코드] 승격 머니 게이트·전방 성적표에 '자본 제약 계좌 지표'(25만원·k·재배정)를 1급 병기 — 분수주 top-k 는 계좌 수익률이 아니다",
    "kind": "code", "owner": "engineer", "priority": 2, "affects_model": False,
    "arm": "champion", "metric": "capital_topk_account_return",
    "summary_out": "", "est_minutes": 40,
    "command": "python3 scripts/_cg564_capital_block_test.py",
    "counterfactual": "현행 champion_promote --require-expectancy 는 분수주 순기대만 본다(CG561: 25만원에서 Δ −0.10%p 과대평가)",
    "success": "champion_promote 후보 리포트와 전방 성적표에 capital 블록(자본 25만/100만, k, 계좌 %/세션, 슬롯 충전율, 재배정 여부)이 출력되고, 기존 판정 로직·기준선은 비트 동일(dry-run 회귀 PASS). 게이트 통과/탈락 기준은 바꾸지 않는다(리포트만).",
    "status": "backlog",
    "note": "설계: scripts/capital_topk_sim.py 를 라이브러리로 import 해 요약 JSON 의 capital 블록을 만든다. 판정 기준 변경은 리뷰보드 승인 대상이므로 '병기(리포트)'만 자율 범위.",
})

new.append({
    "id": "CG565",
    "title": "[돈·최근국면] h1 arm k=2(25만원 슬롯 12.5만원·재배정 후보 k)의 최근 3개월 순기대 — k=4 로 잰 최근 붕괴(CG555)가 작은 바스켓에서도 같인가",
    "kind": "experiment", "owner": "engineer", "priority": 1, "affects_model": False,
    "arm": "LBL_overnight_h1", "metric": "fillable_topk_expectancy",
    "summary_out": "reports/overnight/cg565_recent_k2_fee0.0005.json", "est_minutes": 6,
    "command": ("docker exec stock_xgboost_ml sh -c 'cd /app && export PYTHONPATH=/app && for F in 0.0005 0.001; do "
                "timeout 900 python -u scripts/fillable_topk_expectancy.py --arm-jsonl /app/reports/overnight/cg534_po.jsonl "
                "--arm-tag LBL_overnight_h1 --control-jsonl /app/reports/overnight/cg534_po.jsonl "
                "--control-tag LS_quant_q30_h5 --stride 1 --exit next_open --entry close --horizon 1 --k 2 "
                "--min-value 5e9 --fee-buy $F --fee-sell $F --tax-sell 0.002 "
                "--date-from 2026-08-26 --date-to 2026-11-09 "
                "--json-out /app/reports/overnight/cg565_recent_k2_fee$F.json; done'"),
    "counterfactual": "CG555 같은 구간 k=4 게이트 OFF: arm −0.474%p/세션(t −1.59) · CG544 전구간 k=2 미측정",
    "success": "사전등록: 최근 3개월 k=2 arm>0 & 앞/뒤 both>0 & t≥2 & 0.4%p 에서도 동일 → '작은 바스켓이 국면 방어'(승격 아님, 후속 실험 근거). 미달이면 '최근 붕괴는 k 무관'으로 축 종결.",
    "status": "pending",
    "note": "2026-11-29 05:5x 엔지니어 자율 신설 — CG561~563 이 남긴 유일한 미측정 셀(최근 국면 × k=2).",
})

for n in new:
    if n["id"] in ids:
        print("skip existing", n["id"])
        continue
    d["items"].append(n)
    print("added", n["id"], n["status"])

d["updated_at"] = datetime.datetime.now().astimezone().isoformat(timespec="seconds")
json.dump(d, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("total items", len(d["items"]))
