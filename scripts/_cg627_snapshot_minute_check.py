"""CG627 — 12-01 예측 스냅샷 압축(최대 0.375 vs 전일 0.724)의 원인 후보를 한 번에 잰다.

배경(실측 2026-12-02 02:2x KST):
  · stock_xgboost_ml 재기동 직후의 일일 예측이 3,170행 전부 confidence ≤ 0.3748
    (전일 11-30 스냅샷은 최대 0.724 · ≥0.55 가 117행) → 라이브 문턱(0.55) 초과 0건 = 신호 0.
  · 같은 시각 minute_close_bars 에 2026-12-01 봉이 **0행**(수집 러너가 02:0x 시작) → 인트라데이
    피처가 전 종목 결측. 12-01 시장은 평균 +0.81% 로 하락장이 아니므로 시장 요인으로는 설명되지 않는다.

이 스크립트는 두 가지를 함께 남긴다:
  ① 예측 스냅샷 분포(당일 vs 전일 기준선) ② 같은 날짜의 분봉 커버리지(원인 후보)
출력 JSON 은 구동기 metric=minute_cover 스키마를 만족한다(추가 키 pred_* 는 정보용).
"""
import argparse
import json
import os
import subprocess
import sys

METRIC = "minute_cover"


def psql(sql: str) -> str:
    env = dict(os.environ)
    cmd = [
        "docker", "exec", "stock_postgres", "sh", "-c",
        'psql -U $POSTGRES_USER -d $POSTGRES_DB -Atc "%s"' % sql.replace('"', "'"),
    ]
    out = subprocess.run(cmd, capture_output=True, text=True, env=env, timeout=120)
    if out.returncode != 0:
        raise RuntimeError(out.stderr[-400:])
    return out.stdout.strip()


def pred_stats(date: str) -> dict:
    row = psql(
        "select count(*), coalesce(round(avg(confidence)::numeric,4),0), "
        "coalesce(round(max(confidence)::numeric,4),0), "
        "count(*) filter (where confidence >= 0.55) from ml_predictions "
        "where prediction_date = date '%s'" % date
    )
    parts = row.split("|") if row else []
    if len(parts) != 4:
        return {"n": 0}
    return {"n": int(parts[0]), "avg": float(parts[1]), "max": float(parts[2]), "n_ge_055": int(parts[3])}


def minute_cover(date: str, panel_universe: int) -> dict:
    row = psql(
        "select count(distinct stock_code), count(*), "
        "coalesce(round(avg(c)::numeric,1),0) from ("
        "select stock_code, count(*) c from minute_close_bars "
        "where trade_date = date '%s' group by 1) t" % date
    )
    parts = row.split("|") if row else []
    codes = int(parts[0]) if parts and parts[0] else 0
    rows = int(parts[1]) if len(parts) > 1 and parts[1] else 0
    bars = float(parts[2]) if len(parts) > 2 and parts[2] else 0.0
    return {
        "n_codes": codes, "n_rows": rows, "median_bars_per_day": bars,
        "panel_cover_frac": round(min(1.0, codes / float(panel_universe)), 4) if panel_universe else 0.0,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--date", required=True)
    ap.add_argument("--baseline-date", default="2026-11-30")
    ap.add_argument("--panel-universe", type=int, default=200)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    pred = pred_stats(a.date)
    base = pred_stats(a.baseline_date)
    mc = minute_cover(a.date, a.panel_universe)

    # 판정: 전일 대비 최대값이 절반 미만이고 문턱 초과가 0 이면 '압축'
    collapsed = bool(pred.get("n")) and pred["max"] < 0.5 * max(base.get("max") or 0.0, 1e-9)
    verdict = "압축" if collapsed else ("정상" if pred.get("n") else "예측 없음")

    out = {
        "metric": METRIC,
        "asof": a.date,
        "baseline_date": a.baseline_date,
        "panel_universe": a.panel_universe,
        "n_dates": 1 if mc["n_codes"] else 0,
        "panel_cover_frac": mc["panel_cover_frac"],
        "median_bars_per_day": mc["median_bars_per_day"],
        "n_codes": mc["n_codes"],
        "thresholds": {"median_bars_per_day": 300, "n_dates": 20, "panel_cover_frac": 0.75},
        "pred": pred,
        "pred_baseline": base,
        "verdict": verdict,
        "detail": (
            f"{a.date} 예측 {pred.get('n',0)}행 · 평균 {pred.get('avg')} · 최대 {pred.get('max')} · "
            f"conf≥0.55 {pred.get('n_ge_055',0)}행 (전일 {a.baseline_date}: 최대 {base.get('max')} · "
            f"≥0.55 {base.get('n_ge_055',0)}행) · 같은 날 분봉 {mc['n_codes']}종목 "
            f"{mc['median_bars_per_day']}봉/일 커버 {mc['panel_cover_frac']}"
        ),
    }
    os.makedirs(os.path.dirname(os.path.abspath(a.out)) or ".", exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
