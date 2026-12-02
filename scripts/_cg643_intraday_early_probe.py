#!/usr/bin/env python3
"""CG643 — 인트라데이 축 '조기 스크린' (본 A/B 전 위험 제거).

WHY (2026-12-03 엔지니어 자율, 장외 틱 — 실행 가능 pending 0건):
  인트라데이(분봉)는 모델 축·조정 축·기존 데이터 축이 전부 닫힌 뒤 남은 **유일한 레버**다.
  그런데 정식 A/B(CG450/CG621)는 20완전일 게이트 때문에 12-09~12-23 에야 시작된다.
  그 전에 "인트라데이 피처에 신호가 아예 없는가"를 알면 6~20일을 버릴지 말지를 지금 정할 수 있다.

  기존 패널(panel_prod200_idc.npz)은 구간이 2025-08-04~2026-11-17 이라 분봉(11-10~)과
  겹치는 날이 6일뿐이어서 스크린이 불가능하다(실측: idc_* 열 비영 1%). 그래서 **최근 25거래일
  패널을 고정 구간으로 새로 빌드**해 분봉과 겹치는 날을 ~16일로 늘린다.

  ⚠ 이 스크립트는 판정기가 아니다. 단일피처 AUC 스크린은 표본이 짧아 노이즈가 크다
  (16일×200종목 ≈ 3,200행). 오직 ① 인트라데이 열이 실제로 채워지는가(커버리지)
  ② |AUC−0.5| ≥ 0.044 인 열이 하나라도 있는가(CG101/CG450 사전문턱 ③) 만 본다.
  성공/실패 판정과 승격은 정식 A/B(CG450·CG621)의 몫이다.

사용(컨테이너, cwd=/app):
  docker exec stock_xgboost_ml python -u /app/scripts/_cg643_intraday_early_probe.py
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import time

PANEL = "/app/app/models/wf/panel_prod200_d25_1202.npz"
PANEL_IDC = "/app/app/models/wf/panel_prod200_d25_1202_idc.npz"
PATCH_REPORT = "/app/reports/overnight/cg643_patch.json"
SCREEN_OUT = "/app/reports/overnight/cg643_screen.json"
SUMMARY = "/app/reports/overnight/cg643_early_intraday.json"


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def run(cmd: list[str]) -> int:
    log("RUN " + " ".join(cmd))
    p = subprocess.run(cmd, cwd="/app", env={**os.environ, "PYTHONPATH": "/app"})
    log(f"rc={p.returncode}")
    return p.returncode


def main() -> int:
    t0 = time.time()

    # 1) 최근 25거래일 패널(고정 구간) — 분봉과 겹치는 날을 늘리는 것이 목적
    if not os.path.exists(PANEL):
        code = run([sys.executable, "-u", "/app/scripts/wf_wave.py",
                    "--days", "25", "--limit", "200", "--universe", "prod",
                    "--panel", PANEL, "--end-date", "2026-12-02",
                    "--folds", "2", "--seeds", "1",
                    "--summary-out", "/app/reports/overnight/cg643_wf_summary.json"])
        if code != 0:
            log("STOP: 패널 빌드 실패")
            return code
    else:
        log("패널 재사용: " + PANEL)

    # 2) 분봉(종가·누적거래량) 인트라데이 열 부착
    if not os.path.exists(PANEL_IDC):
        code = run([sys.executable, "-u", "/app/scripts/patch_panel_intraday.py",
                    "--in", PANEL, "--out", PANEL_IDC,
                    "--table", "minute_close_bars", "--report", PATCH_REPORT])
        if code != 0:
            log("STOP: 인트라데이 패치 실패")
            return code
    else:
        log("패치본 재사용: " + PANEL_IDC)

    # 3) 단일피처 스크린(누수 게이트 + 인트라데이 신호)
    code = run([sys.executable, "-u", "/app/scripts/panel_feature_screen.py",
                "--panel", PANEL_IDC, "--horizon", "5", "--q", "0.30",
                "--top", "40", "--out", SCREEN_OUT])
    if code != 0:
        log("STOP: 스크린 실패")
        return code

    # 4) 요약 — 인트라데이 열만 추린다
    patch = json.load(open(PATCH_REPORT)) if os.path.exists(PATCH_REPORT) else {}
    screen = json.load(open(SCREEN_OUT))
    idc = [r for r in screen["rows"] if str(r["feature"]).startswith("idc_")]
    idc.sort(key=lambda r: -(r.get("auc_abs_edge") or 0))
    out = {
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "panel": PANEL_IDC,
        "panel_rows": screen.get("rows") and None,
        "patch": {k: patch.get(k) for k in
                  ("table", "rows", "rows_with_bars", "with_bars_ratio",
                   "n_features_before", "n_features_after", "date_range")
                  if k in patch},
        "patch_date_coverage": (patch.get("date_coverage") or {}).get("per_date"),
        "screen_summary": {"leak": screen.get("leak", [])[:10],
                           "n_leak": len(screen.get("leak", [])),
                           "n_market": len(screen.get("market", [])),
                           "n_dead": len(screen.get("dead", []))},
        "intraday": [{"feature": r["feature"], "auc": r.get("auc"),
                      "auc_abs_edge": r.get("auc_abs_edge"),
                      "ic_mean": r.get("ic_mean"), "ic_t": r.get("ic_t"),
                      "fill": r.get("fill"), "coverage_gap": r.get("coverage_gap")}
                     for r in idc],
        "elapsed_min": round((time.time() - t0) / 60, 1),
    }
    with open(SUMMARY, "w") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    log("요약 기록: " + SUMMARY)
    log("인트라데이 상위: " + json.dumps(out["intraday"][:3], ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
