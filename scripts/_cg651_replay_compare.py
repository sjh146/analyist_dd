"""CG651 — 재계산(replay) vs 라이브 발행 점수 순위 비교(읽기 전용).

CG637 은 2026-11-27 에서 ρ −0.06 을 얻어 '계측기 무효'로 판정했다.
그런데 그 시점 라이브는 **이전 챔피언**(champ-20261002T024420)이었고 재계산은 champion/
디렉터리의 199피처 모델(11-27 교체본)을 로드했다 → 서로 다른 모델을 비교한 것이다.
12-01 부터 라이브 model_version 이 champ-20261127T133054 로 바뀌었으므로, 교체 이후
날짜에서 다시 재면 계측기가 유효한지 판정할 수 있다.

입력: replay JSON(--dump-scores 산출) · ml_predictions(날짜, 종목, confidence)
출력: stdout + JSON
"""
import json
import math
import subprocess
import sys


def spearman(xs, ys):
    def rank(v):
        order = sorted(range(len(v)), key=lambda i: v[i])
        r = [0.0] * len(v)
        i = 0
        while i < len(order):
            j = i
            while j + 1 < len(order) and v[order[j + 1]] == v[order[i]]:
                j += 1
            avg = (i + j) / 2.0 + 1
            for k in range(i, j + 1):
                r[order[k]] = avg
            i = j + 1
        return r
    rx, ry = rank(xs), rank(ys)
    n = len(xs)
    mx, my = sum(rx) / n, sum(ry) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(rx, ry))
    vx = sum((a - mx) ** 2 for a in rx) ** 0.5
    vy = sum((b - my) ** 2 for b in ry) ** 0.5
    return cov / (vx * vy) if vx and vy else float("nan")


def pearson(xs, ys):
    n = len(xs)
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((a - mx) * (b - my) for a, b in zip(xs, ys))
    vx = sum((a - mx) ** 2 for a in xs) ** 0.5
    vy = sum((b - my) ** 2 for b in ys) ** 0.5
    return cov / (vx * vy) if vx and vy else float("nan")


def live_scores(date):
    q = ("select stock_code, confidence from ml_predictions "
         f"where prediction_date = '{date}'")
    out = subprocess.run(
        ["docker", "exec", "stock_postgres", "sh", "-c",
         f'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "{q}"'],
        capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise SystemExit(f"DB 조회 실패: {out.stderr[:300]}")
    d = {}
    for line in out.stdout.strip().splitlines():
        if "|" not in line:
            continue
        c, v = line.split("|", 1)
        try:
            d[c.strip()] = float(v)
        except ValueError:
            pass
    return d


def main():
    date = sys.argv[1] if len(sys.argv) > 1 else "2026-12-02"
    replay_path = sys.argv[2] if len(sys.argv) > 2 else \
        "services/xgboost-ml/reports/cg651_replay_1202.json"
    d = json.load(open(replay_path))
    rep = d["dates"][date]["score_by_code"]
    live = live_scores(date)
    codes = sorted(set(rep) & set(live))
    xs = [rep[c] for c in codes]
    ys = [live[c] for c in codes]
    mean_ratio = (sum(xs) / len(xs)) / (sum(ys) / len(ys)) if sum(ys) else None
    top = lambda v, n: [c for c, _ in sorted(zip(codes, v), key=lambda t: -t[1])][:n]
    res = {
        "date": date,
        "n": len(codes),
        "replay": {"mean": round(sum(xs) / len(xs), 4), "max": round(max(xs), 4)},
        "live": {"mean": round(sum(ys) / len(ys), 4), "max": round(max(ys), 4)},
        "mean_ratio": round(mean_ratio, 3) if mean_ratio else None,
        "pearson": round(pearson(xs, ys), 4),
        "spearman": round(spearman(xs, ys), 4),
        "top10_overlap": len(set(top(xs, 10)) & set(top(ys, 10))),
        "top20_overlap": len(set(top(xs, 20)) & set(top(ys, 20))),
    }
    print(json.dumps(res, ensure_ascii=False, indent=2))
    with open(f"data/reports/cg651_replay_vs_live_{date.replace('-', '')}.json", "w",
              encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
