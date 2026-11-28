#!/usr/bin/env python3
"""CG550·CG551 백로그 등록 (2026-11-29 01:2x, 엔지니어 자율).

배경 실측: CG549 의 "150종목 유니버스에서 h1 arm k=4 가 0.4%p 비용에서도 산다"는 결론은
같은 기간 비교가 아니다 — 150u 덤프는 2025-10-14~2026-09-09(224세션, panel_150u.npz 는
2026-09-25 빌드), prod 덤프는 2025-09-12~2026-11-09(280세션). CG547 이 보여준 '최근 절반
약화'는 150u 창에 아예 포함되지 않는다 → 유니버스 효과와 기간 효과가 교락돼 있다.
"""
import json
import copy

P = "/home/jhshi/analyist_dd/docs/QUANT_MODEL_BACKLOG.json"
b = json.load(open(P, encoding="utf-8"))
ids = {i["id"] for i in b["items"]}
base = next(i for i in b["items"] if i["id"] == "CG549")


def new(iid, **kw):
    it = copy.deepcopy(base)
    it.update({"id": iid, "created_at": "2026-11-29T01:25:00+09:00",
               "summary_out": "", "depends_on": []})
    it.update(kw)
    return it


cg550 = new(
    "CG550",
    title=("[돈·같은 기간] 150종목 우위가 **유니버스 효과**인가 **기간 효과**인가 — prod 덤프를 "
           "150u 와 동일 구간(2025-10-14~2026-09-09)으로 잘라 같은 프로토콜로 재측정, 0.3/0.4%p"),
    priority=1, est_minutes=8, affects_model=False,
    command=("docker exec stock_xgboost_ml sh -c 'cd /app && export PYTHONPATH=/app && "
             "for F in 0.0005 0.001; do timeout 1200 python -u scripts/fillable_topk_expectancy.py "
             "--arm-jsonl /app/reports/overnight/cg534_po.jsonl --arm-tag LBL_overnight_h1 "
             "--control-jsonl /app/reports/overnight/cg534_po.jsonl --control-tag LS_quant_q30_h5 "
             "--stride 1 --exit next_open --entry close --horizon 1 --k 4 --min-value 5e9 "
             "--date-from 2025-10-14 --date-to 2026-09-09 "
             "--fee-buy $F --fee-sell $F --tax-sell 0.002 "
             "--json-out /app/reports/overnight/cg550_prod_samewindow_fee${F}.json; done'"),
    counterfactual=("같은 구간·같은 프로토콜의 150u 셀 = cg549_150u_k4_gate5_fee{0.0005,0.001}.json 의 "
                    "게이트 무시 전표본(conditions.fillable.k.4): arm +0.531/+0.431%p · Δ(대조) +0.482(t 2.99) · "
                    "Δ(풀) +0.414(t 3.25) · 분할 +0.493/+0.370 · 224세션. prod 전구간(280세션) 같은 k4: "
                    "arm +0.157/+0.057 · Δ +0.273(t 2.66) · 0.4%p 에서 분할 unstable"),
    success=("사전등록(변경 금지): ① 판정 셀 = cg550_prod_samewindow_fee0.0005 의 conditions.fillable.k.4: "
             "arm>0 & Δ(대조)≥+0.1%p & t≥2 & 분할 both_positive → '같은 기간에서도 prod 49종목은 산다' "
             "② 두 파일(0.3/0.4%p) 전량 집계 — 전 조건 동시 충족만 신호 ③ 같은 기간 prod arm − 150u arm "
             "차이를 숫자로 기록: 차이 ≥ +0.2%p 면 '유니버스 효과 아님(기간 효과)', ≤ +0.1%p 면 '유니버스 폭이 레버' "
             "④ rc!=0 = 실행실패(노이즈로 쓰지 않는다)"),
    expected=("150u 우위의 상당부분이 기간(2026-09-10~11-09 제외) 때문일 가능성이 높다 — 그 구간이 "
              "CG547 에서 가장 약했던 구간이기 때문. 이 항목이 '유니버스 확장' 승인 요청의 선행 조건이다."),
    cost="8분(기존 덤프 재사용, 학습 0 — DB 읽기 전용)",
    note=("2026-11-29 01:2x 엔지니어 자율(CG547·CG549 교락 발견). 150u 는 224세션(2025-10-14~2026-09-09), "
          "prod 는 280세션(2025-09-12~2026-11-09) → '유니버스가 넓으면 0.4%p 에서도 산다'는 비교에 "
          "**최근 2개월이 빠져 있다**(panel_150u.npz mtime 2026-09-25, 마지막 거래일 2026-09-09). "
          "라벨·유니버스 규칙 변경 아님 — 측정만. 승격 아님."),
)

cg551 = new(
    "CG551",
    title=("[데이터 축·신선도] panel_150u 가 2026-09-09 에서 멈춰 있다 — 150종목 유니버스 결론이 "
           "2.5개월 묵은 창에서 나온다 (end-date 고정 재빌드)"),
    kind="data", priority=4, est_minutes=240, affects_model=True, status="needs_setup",
    command=("docker exec stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=2 timeout 21600 python -u "
             "scripts/wf_wave.py --days 420 --limit 150 --universe prod "
             "--panel /app/app/models/wf/panel_150u_v2.npz --end-date 2026-12-05'"),
    counterfactual=("현행 panel_150u.npz(2026-09-25 빌드·마지막 거래일 2026-09-09) vs "
                    "panel_prod200_v6o.npz(마지막 거래일 2026-11-09) — 150u 만 2개월 낡음"),
    success=("① rc=0 · panel_150u_v2.npz 생성 ② sidecar 마지막 거래일 ≥ 2026-11-09 "
             "③ 생성 직후 scripts/panel_feature_screen.py 누수 게이트(단일피처 |AUC−0.5|>0.25 0개) "
             "④ 같은 프로토콜로 k4·50억 재측정해 최근 구간 포함 여부를 확인"),
    expected="150u 를 최신 창으로 재빌드하면 CG549 의 '넓은 유니버스 우위'가 최근 국면에서도 유지되는지 바로 판정할 수 있다.",
    cost="4시간(est 240분) — 장외 창에서만. 체크포인트 재개 + --end-date 고정 필수",
    note=("2026-11-29 01:2x 엔지니어 자율. wf_wave.build_panel 은 end=now 라서 --end-date 를 고정하지 않으면 "
          "체크포인트가 매일 폐기된다(교훈 2026-09-28). status=needs_setup: 선행은 CG464(prod200_v7)와 "
          "같은 장시간 빌드 창이며, 컨테이너 timeout(21600s)을 est 와 함께 맞췄다. 실행 착수는 런처/수동."),
)

for it in (cg550, cg551):
    if it["id"] in ids:
        print("이미 있음:", it["id"])
    else:
        b["items"].append(it)
        print("등록:", it["id"])

b["updated_at"] = "2026-11-29T01:25:00+09:00"
json.dump(b, open(P, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print("items:", len(b["items"]))
