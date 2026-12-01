"""CG637 — 라이브 발행 점수의 날짜간 순위 안정성(같은 60종목, 11-27 vs 11-30)."""
import json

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
    codes = set(d["dates"]["2026-11-27"]["score_by_code"])
    d27, d30 = {}, {}
    for line in open(f"{BASE}/cg635_db_1127.txt"):
        line = line.strip()
        if "|" in line:
            c, v = line.split("|")[:2]
            if c in codes:
                d27[c] = float(v)
    for line in open(f"{BASE}/cg635_db_1130.txt"):
        line = line.strip()
        if "|" in line:
            c, v = line.split("|")[:2]
            if c in codes:
                d30[c] = float(v)
    common = sorted(set(d27) & set(d30))
    a = [d27[c] for c in common]
    b = [d30[c] for c in common]
    print(json.dumps({
        "n": len(common),
        "live_spearman_1127_vs_1130": round(pearson(rank(a), rank(b)), 4),
        "live_pearson": round(pearson(a, b), 4),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
