#!/usr/bin/env python3
"""CG688 등록 + 선행 누락·야간 창·오탐 근거 정리 (2026-12-06 장외 틱, 엔지니어 자율).

바꾸는 것
  1) CG464(panel_prod200_v7 빌드): timeout 36300→28800(8h) · est 240→480 — 23:00 착수 시
     09:06 종료(=개장 직후 CPU 점유)를 막고, 2밤 체크포인트 재개로 완주시키기 위한 값.
  2) CG657·CG662: v7 패널을 읽는데 빌드 착수 30~40분 뒤로 잡혀 있었다 → depends_on CG464
     + not_before 2026-12-16T20:00.
  3) CG450: 명령이 쓰는 panel_prod200_idwin.npz 가 아직 없다(CG617 이 12-09 에 만든다)
     → not_before 2026-12-07T20:00 → 2026-12-10T00:30 + depends_on CG617.
  4) CG688 신설: idwin 패널 도착 직후 idc_ 14피처 조기 스크린(10분) — CG450 240분 스윕 전 게이트.
  5) 근거 기록: CG667(krx_short_selling VOLUME 경보 = 범위 축소 오탐), XR62(event_rolling 재동결·재적재).
"""
from __future__ import annotations

import json
import shutil
from datetime import datetime

P = "docs/QUANT_MODEL_BACKLOG.json"
NOW = datetime.now().astimezone().isoformat(timespec="seconds")

with open(P, encoding="utf-8") as f:
    d = json.load(f)
items = {i.get("id"): i for i in d["items"]}

if "CG688" in items:
    raise SystemExit("CG688 이 이미 있다 — 중복 등록 금지(수동 확인)")

# ── 1) CG464: 야간 창 정합 ────────────────────────────────────────────────
cg464 = items["CG464"]
old_cmd = cg464["command"]
assert "timeout 36300" in old_cmd, old_cmd
cg464["command"] = old_cmd.replace("timeout 36300", "timeout 28800")
cg464["est_minutes"] = 480
cg464["note"] = (str(cg464.get("note") or "") +
    " | 2026-12-06 02:4x 엔지니어 수리(야간 창·의존성): ① 컨테이너 timeout 36,300(10.1h)은 23:00 착수 시 "
    "09:06 종료 = 개장 직후까지 CPU 점유(장중 가드는 '시작'만 막는다 — 실측 교훈 2026-09-28). "
    "실측 처리율 1.10 pair/s(U3 로그 2026-09-29)로 52,155페어 = 13.2h 이므로 10.1h 로는 반드시 잘린다 "
    "→ timeout 28,800(8h)·est_minutes 480(=1회 실행 상한, 23:00→07:00)으로 야간 창에 맞추고 rc=124 는 "
    "기존 규칙대로 '체크포인트 재개' pending(재시도 3회)으로 2밤에 완주한다. ② CG657(12-14 23:30)·"
    "CG662(12-14 23:40) 은 이 빌드 착수 30~40분 뒤에 v7 패널을 읽도록 잡혀 있었다(구조적 실패) → "
    "depends_on=['CG464'] + not_before 2026-12-16T20:00.")

# ── 2) CG657·CG662: 빌드 완료에 종속 ─────────────────────────────────────
for _id in ("CG657", "CG662"):
    it = items[_id]
    it["depends_on"] = ["CG464"]
    it["not_before"] = "2026-12-16T20:00:00+09:00"
    it["note"] = (str(it.get("note") or "") +
        f" | {NOW} 엔지니어: v7 패널 산출물(CG464)에 depends_on 고정 — 이전 not_before 는 빌드 착수 "
        "30~40분 뒤라 구조적으로 실패했을 배치였다(CG464 timeout 8h×2밤).")

# ── 3) CG450: 선행 패널 누락 ─────────────────────────────────────────────
cg450 = items["CG450"]
cg450["not_before"] = "2026-12-10T00:30:00+09:00"
cg450["depends_on"] = ["CG617"]
cg450["note"] = (str(cg450.get("note") or "") +
    " | 2026-12-06 02:4x 엔지니어 수리(선행 누락): 명령이 쓰는 /app/app/models/wf/panel_prod200_idwin.npz 가 "
    "**존재하지 않는다**(컨테이너 ls 확인 — v6o_mho·smoke 계열만 있음). 그 패널은 CG617(12-09 20:10)이 만든다. "
    "not_before 12-07 20:00 이면 12-07 밤에 패널 없이 실행돼 즉시 실패했을 것이다 → not_before "
    "2026-12-10T00:30 + depends_on=['CG617']. ⚠ 이 항목 앞에 CG688(조기 스크린, 10분)이 먼저 돈다.")

# ── 4) CG688 신설: idc_ 조기 스크린 게이트 ───────────────────────────────
d["items"].append({
    "id": "CG688",
    "kind": "panel_feature_screen",
    "owner": "engineer",
    "status": "pending",
    "priority": 0,   # 게이트 — 같은 시각대의 CG450(priority 1)보다 먼저 집히게 한다
    "not_before": "2026-12-10T00:20:00+09:00",
    "depends_on": ["CG617"],
    "affects_model": False,
    "metric": "panel_feature_screen",
    "title": "[데이터 축·게이트] idwin 패널 도착 즉시 idc_ 14피처를 단변량으로 먼저 채점 — 240분 스윕(CG450) 전에 '정보 없음'을 10분으로 가른다",
    "hypothesis": "minute_close_bars 종가-only 14피처(idc_)가 라벨(h5 분위0.3)에 대해 단변량 정보(|AUC−0.5|≥0.044)를 "
                  "가지지 못한다면, CG450 의 240분 5폴드×5시드 스윕은 '커버리지·선별' 문제로 귀결될 뿐이므로 먼저 접어야 한다.",
    "counterfactual": "같은 패널의 기존 시간가변 상위군(변동성·모멘텀) — 실측 참조: v6o_mho 스크린에서 시간가변 최고 |AUC−0.5|≈0.05(변동성군, IC t<1.3)",
    "success": "사전등록: ① idc_ 열 비영 커버리지 ≥0.5(미달이면 측정무효 — CG450 ①과 같은 문턱) "
               "② 누수 의심(|AUC−0.5|>0.25) 0개 ③ idc_ 중 |AUC−0.5| ≥0.044 또는 |IC t| ≥2 인 피처 ≥1 → CG450 진행. "
               "①·③ 미달이면 '전구간 분봉도 모델 레버 아님'으로 데이터 축을 조기 종결하고 CG450 을 closed_rejected 로 내린다.",
    "command": ("docker exec stock_xgboost_ml sh -c 'cd /app && timeout 1800 python -u scripts/panel_feature_screen.py "
                "--panel /app/app/models/wf/panel_prod200_idwin.npz --horizon 5 --q 0.30 --top 40 "
                "--out /app/reports/overnight/cg688_idwin_screen.json'"),
    "est_minutes": 12,
    "expected": "12-09 밤 240분짜리 스윕을 걸기 전에 마지막 미측정 데이터 계열(종가-only 분봉)의 정보량을 10분으로 확정한다.",
    "note": f"{NOW} 엔지니어 자율(장외 틱·실행가능 pending 0건·규칙 4). 근거: CG617 이 만드는 idwin 패널(45일 창)의 "
            "idc_ 커버리지는 패치 리포트로만 확인되고 정보량은 아무도 안 봤다 — CG450 ③이 그 판정을 240분 스윕 안에 넣었지만, "
            "커버리지 미달 패널에 스윕을 걸면 4시간을 버린다(CG683 前例: 조기 스크린 1/11 문턱으로 축 종결). "
            "우선순위 0 은 '게이트'라는 뜻이며 판정 계약(사전문턱)은 CG450 과 동일하게 유지한다.",
    "created_at": NOW,
    "updated_at": NOW,
})

# ── 5) 근거 기록 ─────────────────────────────────────────────────────────
if "CG667" in items:
    items["CG667"]["note"] = (str(items["CG667"].get("note") or "") +
        " | 2026-12-06 02:4x 엔지니어 실측(오탐 근거 확정): krx_short_selling 일별 행수 2,602→390 (2026-11-18 기점)은 "
        "**수집 범위 축소**이지 데이터 손실이 아니다 — 일별 행수=고유 종목수(1행/종목), 패널 200종목 커버 "
        "11-17 200/200 · 11-24 199/200 · 12-03 199/200. 표 전체 기준선(2,601행/일)은 범위 축소 전 구간 값이라 "
        "×0.107 경보가 매 틱 뜬다. '최근7일 일평균'도 달력일 기준이라 주말 0행이 분모에 들어가 277.1/일로 더 낮다"
        "(거래일 5일 합 1,935행 → 387/일). 모델 입력 영향 0 → VOLUME 경보를 패널 커버 교차판정으로 바꾸는 본안 승인이 여전히 필요.")

if "XR62" in items:
    items["XR62"]["note"] = (str(items["XR62"].get("note") or "") +
        " | 2026-12-06 02:4x 엔지니어 실측: event_rolling_features 가 **다시 동결**돼 있었다 — max(trade_date)=2026-12-01 "
        "(computed 12-02) vs event_features 12-03 · market_data 12-04. 크론·틱 어디에도 build_event_rolling 배선이 없다(수동 실행만). "
        "재적재 실행(36.8s · 소스 237,844행 → 출력 850,586행 · persisted +6행, 신규 2거래일 이벤트는 6종목뿐) 후 max=12-03 확인. "
        "대책은 상시 갱신 배선(크론 수정=승인 대상) — 그 전까지 이 표는 이벤트 적재 후 수동 재실행이 필요하다. "
        "⚠ 이 축은 CG376 에서 Δ−0.0005(노이즈)로 닫혔으므로 성능 레버가 아니라 데이터 위생 항목이다.")

d["updated_at"] = NOW
shutil.copy2(P, P + ".bak_cg688")
with open(P, "w", encoding="utf-8") as f:
    json.dump(d, f, ensure_ascii=False, indent=2)
    f.write("\n")
print("ok items=", len(d["items"]), "| CG464 est", items["CG464"]["est_minutes"],
      "| CG450 nb", items["CG450"]["not_before"], "| new", "CG688" in items)
