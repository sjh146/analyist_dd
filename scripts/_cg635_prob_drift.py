#!/usr/bin/env python3
"""CG635: 배포 챔피언 확률 스케일 드리프트 측정 (읽기 전용).

배경: 신호 수가 11-26 160 → 11-30 117 → 12-01 0 으로 줄었는데, CG632/CG634 는
원천 결손으로 설명하지 못했다(공매도 0대체 −0.3%, 이벤트 0대체는 부호 반대).
남은 가설: 임계값 0.55 는 고정인데 **확률 분포 자체가 레벨 시프트**했다.

측정:
 ① 날짜별 분포 통계(n·mean·std·p10/p50/p90·max·conf≥0.55·conf≥0.5)
 ② 기준창(첫 30거래일) 대비 날짜별 PSI(10분위) — PSI>0.25 를 '유의 이동'으로 표기
 ③ 연속 날짜 간 평균 하락폭 최대 지점 = 레벨 시프트 후보일
 ④ 같은 종목 짝 비교(전일 vs 당일) — 하락이 횡단면 전반인지 확인
 ⑤ 12-01(입력 결손일)을 분리 표기 — 원천 결손 효과와 드리프트를 섞지 않는다

출력: data/reports/cg635_prob_drift.json (+ 콘솔 요약)
"""
import argparse
import json
import math
import subprocess
from datetime import datetime

PSQL = ["docker", "exec", "stock_postgres", "psql", "-U", "stock_user",
        "-d", "stock_trading", "-At", "-F", "|"]


def q(sql: str):
    out = subprocess.run(PSQL + ["-c", sql], capture_output=True, text=True, check=True)
    return [line.split("|") for line in out.stdout.strip().splitlines() if line]


def parse_qarr(s: str):
    return [float(x) for x in s.strip("{}").split(",")] if s and s != "" else []


def ks_2samp(a, b):
    """KS 통계량 (sorted 입력 불필요)."""
    a, b = sorted(a), sorted(b)
    n, m = len(a), len(b)
    if not n or not m:
        return 0.0
    i = j = 0
    d = 0.0
    while i < n and j < m:
        if a[i] <= b[j]:
            i += 1
        else:
            j += 1
        d = max(d, abs(i / n - j / m))
    return d


def psi(ref, cur, bins=10):
    """PSI: 기준 분포의 분위 경계로 10구간."""
    if not ref or not cur:
        return None
    s = sorted(ref)
    edges = [s[min(len(s) - 1, int(len(s) * k / bins))] for k in range(1, bins)]
    edges = sorted(set(edges))

    def hist(vals):
        cnt = [0] * (len(edges) + 1)
        for v in vals:
            k = 0
            while k < len(edges) and v > edges[k]:
                k += 1
            cnt[k] += 1
        tot = len(vals)
        return [max(c / tot, 1e-6) for c in cnt]

    r, c = hist(ref), hist(cur)
    return sum((ci - ri) * math.log(ci / ri) for ri, ci in zip(r, c))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="data/reports/cg635_prob_drift.json")
    ap.add_argument("--ref-days", type=int, default=30)
    ap.add_argument("--pairs", default="2026-11-24:2026-11-25,2026-11-16:2026-11-17,2026-11-30:2026-12-01")
    args = ap.parse_args()

    rows = q("""
        select prediction_date, count(*),
               round(avg(confidence)::numeric,5), round(stddev(confidence)::numeric,5),
               round(min(confidence)::numeric,5), round(max(confidence)::numeric,5),
               percentile_cont(array[0.1,0.5,0.9]) within group (order by confidence)::text,
               count(*) filter (where confidence>=0.55),
               count(*) filter (where confidence>=0.5)
        from ml_predictions group by 1 order by 1;
    """)
    if not rows:
        raise SystemExit("ml_predictions 비어 있음")
    daily = []
    for r in rows:
        daily.append({
            "date": r[0], "n": int(r[1]), "mean": float(r[2]), "std": float(r[3]),
            "min": float(r[4]), "max": float(r[5]), "q": parse_qarr(r[6]),
            "n_055": int(r[7]), "n_050": int(r[8]),
        })

    # 기준창 = 첫 ref_days 날짜의 행 표본
    ref_dates = [d["date"] for d in daily[:args.ref_days]]
    ref_vals = []
    chunk = 5000
    for i in range(0, len(ref_dates), 200):
        in_sql = ",".join("'%s'" % d for d in ref_dates[i:i + 200])
        for r in q(f"select confidence from ml_predictions where prediction_date in ({in_sql})"):
            ref_vals.append(float(r[0]))
    ref_vals = ref_vals[:chunk * 40]

    for d in daily:
        v = [float(r[0]) for r in q(
            f"select confidence from ml_predictions where prediction_date='{d['date']}'")]
        d["psi_vs_ref"] = round(psi(ref_vals, v), 4) if ref_vals else None
        d["ks_vs_ref"] = round(ks_2samp(ref_vals, v), 4) if ref_vals else None
        d["mean_gap_ref"] = round(d["mean"] - (sum(ref_vals) / len(ref_vals)), 4) if ref_vals else None

    # 레벨 시프트 후보: 연속 날짜 평균 하락 최대
    drops = []
    for a, b in zip(daily, daily[1:]):
        drops.append({"from": a["date"], "to": b["date"],
                      "d_mean": round(b["mean"] - a["mean"], 4),
                      "d_n055": b["n_055"] - a["n_055"]})
    drops.sort(key=lambda x: x["d_mean"])

    # 같은 종목 짝 비교
    pairs_out = []
    for spec in args.pairs.split(","):
        if ":" not in spec:
            continue
        d1, d2 = spec.split(":")
        r1 = {r[0]: float(r[1]) for r in q(
            f"select stock_code, confidence from ml_predictions where prediction_date='{d1}'")}
        r2 = {r[0]: float(r[1]) for r in q(
            f"select stock_code, confidence from ml_predictions where prediction_date='{d2}'")}
        common = set(r1) & set(r2)
        if not common:
            pairs_out.append({"a": d1, "b": d2, "n_common": 0})
            continue
        diffs = [r2[c] - r1[c] for c in common]
        pairs_out.append({
            "a": d1, "b": d2, "n_common": len(common),
            "mean_a": round(sum(r1[c] for c in common) / len(common), 5),
            "mean_b": round(sum(r2[c] for c in common) / len(common), 5),
            "mean_diff": round(sum(diffs) / len(diffs), 5),
            "frac_down": round(sum(1 for x in diffs if x < 0) / len(diffs), 4),
            "n055_a": sum(1 for c in common if r1[c] >= 0.55),
            "n055_b": sum(1 for c in common if r2[c] >= 0.55),
        })

    summary = {
        "generated_at": datetime.now().isoformat(timespec="seconds"),
        "n_dates": len(daily), "span": [daily[0]["date"], daily[-1]["date"]],
        "ref_dates": [ref_dates[0], ref_dates[-1]], "ref_mean": round(sum(ref_vals) / len(ref_vals), 5) if ref_vals else None,
        "largest_mean_drops": drops[:3],
        "recent": daily[-12:],
        "pairs": pairs_out,
        "daily": daily,
    }
    with open(args.out, "w") as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)

    print(f"n_dates={len(daily)} span={daily[0]['date']}~{daily[-1]['date']} ref_mean={summary['ref_mean']}")
    print("최대 평균 하락:", json.dumps(drops[:3], ensure_ascii=False))
    for d in daily[-8:]:
        print(f"{d['date']} n={d['n']} mean={d['mean']:.4f} p50={d['q'][1]:.4f} "
              f"max={d['max']:.4f} n055={d['n_055']} PSI={d['psi_vs_ref']} KS={d['ks_vs_ref']}")
    for p in pairs_out:
        print("pair", p)
    print("saved", args.out)


if __name__ == "__main__":
    main()
