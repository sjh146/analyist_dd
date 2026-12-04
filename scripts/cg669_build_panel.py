#!/usr/bin/env python3
"""CG670 — CG669(유니버스 A/B)용 실험 패널 빌드 전용 런처.

왜 별도 스크립트인가(실측 2026-12-04 19:2x): CG669 는 `panel_liq250.npz` 를 전제로 등록됐는데
그 파일이 **없다**(스모크 `panel_smoke_liq25_ls.npz` 만 존재). `wf_wave.py` 로 빌드하면
build_panel 뒤에 CONFIGS 전체 sweep 까지 돌아 5~7시간이 더 들고, 그 산출물은 CG669 의 짝 비교에
쓰이지 않는다 → **빌드만** 떼어낸다.

빌드 로직은 복제하지 않는다: `wf_wave.build_panel` 을 그대로 import 해 호출한다(정의가 갈라지면
기준선·대조군과의 비교가 무의미해진다 — rebuild_panel.py 와 같은 규약).
체크포인트: build_panel 내부 feature_pipeline 이 남기므로 `--end-date` 고정이 전제다
(end_date 가 밀리면 체크포인트가 매일 폐기된다 — 2026-09-28 교훈).

사용(컨테이너 안):
  python -u /app/scripts/cg669_build_panel.py \
    --panel-out /app/app/models/wf/panel_liq250.npz \
    --codes-file /app/reports/overnight/panel_universe_liq250.txt \
    --days 470 --end-date 2026-11-17 --limit 250
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import wf_wave  # noqa: E402  (빌드 정의 단일 진실원 — import 만)

BASELINE_BASENAMES = {
    "panel_420.npz", "panel_prod200.npz", "panel_prod200_v6o_mh.npz",
    "panel_420_asofpatch.npz", "panel_liq250.npz.bak",
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel-out", required=True, help="새 패널 경로(기준선 덮어쓰기 금지)")
    ap.add_argument("--codes-file", required=True, help="고정 코드 목록(한 줄 1코드)")
    ap.add_argument("--days", type=int, default=470)
    ap.add_argument("--end-date", required=True, help="구간 끝 YYYY-MM-DD (체크포인트 재개 전제)")
    ap.add_argument("--limit", type=int, default=250)
    a = ap.parse_args()

    if os.path.basename(a.panel_out) in BASELINE_BASENAMES:
        print(f"거부: {a.panel_out} 는 기준선/기존 패널 경로다 — 새 파일명을 쓰라")
        return 2
    if not os.path.exists(a.codes_file):
        print(f"거부: 코드 목록 없음 {a.codes_file}")
        return 2

    t0 = time.time()

    def log(m):
        print(f"[{time.strftime('%H:%M:%S')}] {m}", flush=True)

    log(f"빌드 시작 panel={a.panel_out} codes={a.codes_file} days={a.days} end={a.end_date}")
    df, names = wf_wave.build_panel(a.panel_out, a.limit, a.days, log=log,
                                   end_date=a.end_date, codes_file=a.codes_file)
    dates = sorted(df["date"].astype(str).unique())
    log(f"빌드 완료 rows={len(df)} dates={len(dates)} ({dates[0]}~{dates[-1]}) "
        f"codes={df['stock_code'].nunique()} feats={len(names)} "
        f"elapsed={(time.time() - t0) / 60:.1f}min")
    log(f"CG669 전제 충족: dates 격자를 대조 패널(panel_prod200_v6o_mh)과 비교하라 "
        f"(--days {a.days} --end-date {a.end_date} 동일)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
