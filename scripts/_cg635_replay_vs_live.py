"""CG635 — 라이브 발행 점수 vs 오프라인 재계산 점수의 같은 종목 순위 비교.

입력
  data/reports/cg635_replay_1127.json  (_cg632_live_input_gap.py --dump-scores 1 산출)
  data/reports/cg635_db_1127.txt       (ml_predictions 2026-11-27 stock_code|confidence)
출력: 같은 종목 짝 상관(pearson/spearman)·평균 비율·top-k 겹침.
읽기 전용.
"""
import json
import statistics as st

BASE = "/home/jhshi/analyist_dd/data/reports"


def rank(v):
    order = sorted(range(len(v)), key=lambda i: v[i])
    r = [0] * len(v)
    for pos, i in enumerate(order):
        r[i] = pos
    return r


def pearson(a, b):
    n = len(a)
    ma, mb = sum(a) / n, sum(b) / n
    cov = sum((a[i] - ma) * (b[i] - mb) for i in range(n))
    va = sum((v - ma) ** 2 for v in a) ** 0.5
    vb = sum((v - mb) ** 2 for v in b) ** 0.5
    return cov / (va * vb) if va * vb else None


def main():
    d = json.load(open(f"{BASE}/cg635_replay_1127.json"))
    key = list(d["dates"])[0]
    rep = d["dates"][key]["score_by_code"]
    db = {}
    for line in open(f"{BASE}/cg635_db_1127.txt"):
        line = line.strip()
        if not line or "|" not in line:
            continue
        c, v = line.split("|")[:2]
        try:
            db[c] = float(v)
        except ValueError:
            continue
    codes = [c for c in rep if c in db]
    x = [rep[c] for c in codes]
    y = [db[c] for c in codes]
    out = {
        "date": key,
        "n_matched": len(codes),
        "replay": {"mean": round(st.mean(x), 4), "p50": round(st.median(x), 4), "max": round(max(x), 4)},
        "live": {"mean": round(st.mean(y), 4), "p50": round(st.median(y), 4), "max": round(max(y), 4)},
        "mean_ratio": round(st.mean(x) / st.mean(y), 4),
        "pearson": round(pearson(x, y), 4),
        "spearman": round(pearson(rank(x), rank(y)), 4),
        "topk_overlap": {},
    }
    for kk in (5, 10, 20):
        a = set(sorted(codes, key=lambda c: -rep[c])[:kk])
        b = set(sorted(codes, key=lambda c: -db[c])[:kk])
        out["topk_overlap"][f"top{kk}"] = f"{len(a & b)}/{kk}"
    ratios = [rep[c] / db[c] for c in codes if db[c] > 0.05]
    out["ratio_median"] = round(st.median(ratios), 4)
    print(json.dumps(out, ensure_ascii=False, indent=1))
    with open(f"{BASE}/cg635_replay_vs_live.json", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)


if __name__ == "__main__":
    main()
