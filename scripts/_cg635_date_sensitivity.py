"""CG635b — 날짜 민감도 점검: 같은 종목의 재계산 점수가 날짜에 따라 움직이는가."""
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
    d = json.load(open(f"{BASE}/cg635_datecheck.json"))
    a = d["dates"]["2026-11-30"]["score_by_code"]
    b = d["dates"]["2026-11-27"]["score_by_code"]
    codes = [c for c in a if c in b]
    x = [a[c] for c in codes]
    y = [b[c] for c in codes]
    print(json.dumps({
        "n": len(codes),
        "pearson_1130_vs_1127": round(pearson(x, y), 4),
        "spearman_1130_vs_1127": round(pearson(rank(x), rank(y)), 4),
        "abs_diff_mean": round(st.mean(abs(x[i] - y[i]) for i in range(len(codes))), 5),
        "score_range": [round(min(x + y), 4), round(max(x + y), 4)],
    }, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
