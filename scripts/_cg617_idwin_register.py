#!/usr/bin/env python3
"""CG617 등록 + CG450 재등록(선행 교체) + CG101 대체(superseded) — 2026-12-01 엔지니어 틱.

왜 (실측 근거, 2026-12-01 07:1x)
- CG450 사전문턱 ①은 '패치 리포트의 인트라데이 열 비영 비율 ≥ 0.5' 다. 그런데 CG450 은
  panel_prod200_v6o.npz(2025-08-04~2026-11-17)를 패치하라고 등록돼 있고, 분봉(minute_close_bars)은
  2026-11-10 부터만 있다. 실측(같은 파일 실측 + reports/overnight/cg450_patch.json):
  rows_with_bars=666 / rows=61,640 = **0.010805(1.08%)**, dates≥11-10 은 314거래일 중 6일(1,188행).
  → 분봉 이력이 20일로 늘어도 이 패널에서는 게이트 ① 이 **구조적으로** 충족 불가다.
- 그런데 CG450 의 success 문구는 '② 미달이면 전구간 분봉도 모델 레버 아님으로 데이터 축을 닫는다'
  이다. 그대로 12-07/12-09 에 돌리면 **측정 아티팩트로 데이터 축이 닫힌다**(스킬: 축 종결도 돈·정합 근거).
- 해소: 분봉 구간을 실제로 덮는 단기 패널(idwin)을 먼저 짓는다(45일 창 → panel 거래일 ~32 중
  분봉 커버 20일 = ~60% ≥ 0.5). CG450 은 그 패널을 쓰도록 command 를 갱신하고 선행을 CG617 로 바꾼다.
- CG101 은 CG388(KIS 30봉 경로 종결) + CG450(idc 경로)로 사실상 대체됐다(항목 자체 note 2026-11-28).
  needs_setup 큐에 남겨 매 틱 경고를 만드는 대신 superseded 로 닫는다.
"""
from __future__ import annotations

import json
from datetime import datetime, timezone, timedelta

PATH = "docs/QUANT_MODEL_BACKLOG.json"
KST = timezone(timedelta(hours=9))
NOW = datetime.now(KST).isoformat(timespec="seconds")

IDWIN_PANEL = "/app/app/models/wf/panel_prod200_idwin.npz"
IDWIN_IDC = "/app/app/models/wf/panel_prod200_idwin_idc.npz"

CG617 = {
    "id": "CG617",
    "title": "[데이터 축·선행] 인트라데이 A/B 전용 단기 패널(idwin) 빌드 — CG450 사전문턱 ①(커버리지 ≥0.5)이 420일 패널에서는 도달 불가",
    "status": "pending",
    "priority": 1,
    "kind": "data_prep",
    "owner": "engineer",
    "affects_model": False,
    "created_at": NOW,
    "updated_at": NOW,
    "not_before": "2026-12-09T20:10:00+09:00",
    "command": (
        "docker exec stock_xgboost_ml sh -c 'cd /app && OMP_NUM_THREADS=2 timeout 18000 python -u "
        "scripts/wf_wave.py --days 45 --limit 200 --universe prod --panel " + IDWIN_PANEL +
        " --end-date 2026-12-09'"
    ),
    "counterfactual": (
        "현행 panel_prod200_v6o.npz(2025-08-04~2026-11-17) — 분봉 구간 겹침 666/61,640행(1.08%), "
        "dates≥2026-11-10 은 314거래일 중 6일 → 인트라데이 열 비영 비율 0.011 로 게이트 0.5 도달 불가"
    ),
    "success": (
        "① rc=0 · panel_prod200_idwin.npz 생성(행수 0 아님·sidecar 존재) ② sidecar 마지막 거래일=2026-12-09 "
        "③ patch_panel_intraday --table minute_close_bars 를 이 패널에 스모크로 돌려 리포트의 "
        "with_bars_ratio ≥ 0.5 (분봉 이력일이 패널 거래일의 절반 이상) ④ scripts/panel_feature_screen.py "
        "누수 게이트(단일피처 |AUC−0.5|>0.25 0개) 통과 ⑤ scripts/feature_window_guard.py 로 "
        "momentum_3_12m 비영(선행 이력이 짧은 창에서 죽지 않았는지) 확인"
    ),
    "hypothesis": (
        "인트라데이 판정은 '패널이 분봉 구간을 덮는가'가 전제인데 420일 패널은 어떤 날짜에 지어도 "
        "커버리지 ≤6% 다(분봉이 2026-11-10 부터). 45일 창으로 지으면 패널 거래일 ~32 중 분봉 20일(~60%)을 "
        "덮어 CG450 의 사전문턱 ①을 만족하고, 5폴드(폴드당 ~6일)×5시드 짝 비교가 성립한다."
    ),
    "expected": "미지 — 패널 자체는 모델 실험이 아니다. 목적은 CG450 이 '커버리지 미달'로 조용히 닫히는 것을 막는 것.",
    "cost": "45일×200종목 ≈ 9,000페어 · 실측 0.42~2.17 pair/s → 70분~6시간(est 180분, timeout 5h)",
    "est_minutes": 180,
    "metric": "panel_build",
    "summary_out": IDWIN_PANEL,
    "note": (
        "2026-12-01 07:1x 엔지니어 자율(장외 틱·실행가능 pending 0건·규칙 4). 실측 근거: "
        "(a) cg450_patch.json rows_with_bars=666/61,640=1.08% · date_range 2025-08-04~2026-11-17 · "
        "(b) v6o 패널 자체 실측 dates≥2026-11-10 은 6일/1,188행 = 1.93% · (c) minute_close_bars 14완전일 "
        "(2026-11-10~11-27, 331봉/일, 커버 0.99). 즉 '이력 20일'만 채워도 게이트 ① 은 안 열린다 — "
        "패널 창이 문제였다. not_before=12-09 20:10 은 CG466 백필이 12-08 봉까지 적재(19:30 실행, "
        "T-1 제공)해 완전일 20 이 되는 시점 + 당일 일봉 크론(18:55) 이후다. ⚠ end-date 핀 2026-12-09 "
        "고정(체크포인트 재개 유효). ⚠ 학습·평가 동시 실행 금지 — 이 항목이 도는 밤에는 다른 pending 을 "
        "not_before 로 미뤄라(구동기 lock 이 1차 방어)."
    ),
}

CG450_NOTE = (
    " | 2026-12-01 07:1x 엔지니어 자율(재등록): **command 의 전제가 틀렸다** — v6o 패널은 분봉 구간을 "
    "1.08%(666/61,640행, 314거래일 중 6일)만 덮어 사전문턱 ①(비영 ≥0.5)이 구조적으로 불가다. "
    "그대로 돌리면 ② 미달 → '데이터 축 닫기'라는 **아티팩트 판정**이 난다(다음 패널 v7 420일도 ~6%). "
    "→ 선행을 CG617(단기 패널 idwin, 45일 창)로 바꾸고 command 를 그 패널 패치로 갱신했다. "
    "CG617 rc=0 + 완전일 ≥20 확인 뒤 pending 승격. 문턱 ①②③④ 는 변경 없음(사전등록 유지)."
)

CG101_NOTE = (
    " | 2026-12-01 07:1x 엔지니어: superseded — 이 클래스의 KIS 30봉 경로는 CG388 로 종결(|t|<1.4), "
    "Naver 전구간 경로는 CG450(idc_ 14피처)이 이어받았다. needs_setup 큐에서 매 틱 '셋업 필요' 경고를 "
    "만들던 중복 항목이라 닫는다(실험 취소 아님 — 후속 항목이 대체)."
)


def main() -> int:
    with open(PATH) as fh:
        d = json.load(fh)
    items = d["items"]
    ids = {it["id"]: it for it in items}

    if "CG617" not in ids:
        items.append(CG617)
        print("added CG617")
    else:
        print("CG617 이미 있음 — 건드리지 않음")

    cg450 = ids["CG450"]
    cg450["command"] = (
        "docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/patch_panel_intraday.py "
        "--in app/models/wf/panel_prod200_idwin.npz --out app/models/wf/panel_prod200_idwin_idc.npz "
        "--table minute_close_bars --report /app/reports/overnight/cg450_patch.json && "
        "OMP_NUM_THREADS=4 timeout 5400 python -u scripts/wf_label_sweep.py --panel " + IDWIN_IDC +
        " --folds 5 --seeds 5 --only CG450_ctl_h5,CG450_intraday_h5 "
        "--dump-preds /app/reports/overnight/cg450_both.jsonl "
        "--summary-out /app/reports/overnight/cg450_summary.json "
        "--out /app/reports/overnight/cg450_sweep.jsonl'"
    )
    cg450["setup_needed"] = (
        "선행 2건: ① CG617(단기 패널 idwin, 45일 창) rc=0 — 현행 v6o/v7(420일) 패널은 분봉 커버리지가 "
        "1.08%/~6% 라 사전문턱 ①(≥0.5)이 도달 불가 ② minute_close_bars 완전일 ≥20(CG466, 추정 12-09 "
        "19:30 적재로 충족). 둘 다 차면 pending 승격 — command 는 이미 idwin 패널 기준으로 갱신됨."
    )
    cg450["updated_at"] = NOW
    cg450["note"] = (cg450.get("note") or "") + CG450_NOTE
    print("updated CG450")

    cg101 = ids["CG101"]
    cg101["status"] = "superseded"
    cg101["updated_at"] = NOW
    cg101["note"] = (cg101.get("note") or "") + CG101_NOTE
    print("superseded CG101")

    d["updated_at"] = NOW
    with open(PATH, "w") as fh:
        json.dump(d, fh, ensure_ascii=False, indent=1)
        fh.write("\n")
    print("wrote", PATH, "items:", len(items))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
