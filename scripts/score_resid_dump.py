#!/usr/bin/env python3
"""예측 덤프에서 '정적 종목 성분을 뺀 잔차 점수' 덤프를 만든다(CG593).

WHY (2026-11-30): CG592 분해 결과 배포 arm 의 AUC 91% 가 정적 종목 정체성(id)이다.
그렇다면 id 를 빼고 시점간 잔차만으로 순위를 매기면 나은가? 를 돈으로 재려면 잔차 점수 덤프가 필요하다.
누수 방지: 종목 평균은 그 날짜 **이전** 날짜들의 그 종목 점수만으로 계산한다(첫 등장 = 자기 점수).
"""
import argparse
import json
from collections import defaultdict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", required=True)
    ap.add_argument("--exp", required=True)
    ap.add_argument("--out-exp", default="CG593_resid")
    ap.add_argument("--mode", choices=["resid", "id"], default="resid",
                    help="resid=점수−종목평균 / id=종목평균(정적 정체성)만")
    ap.add_argument("--out", required=True)
    a = ap.parse_args()
    rows = []
    with open(a.dump) as f:
        for line in f:
            d = json.loads(line)
            if (d.get("exp") == a.exp and d.get("y_true") is not None
                    and d.get("y_pred") is not None):
                rows.append(d)
    if not rows:
        raise SystemExit(f"exp 없음: {a.exp}")
    by_date = defaultdict(list)
    for r in rows:
        by_date[r["date"]].append(r)
    hist = defaultdict(list)
    n = 0
    with open(a.out, "w") as f:
        for dt in sorted(by_date):
            rs = by_date[dt]
            for r in rs:
                h = hist[r["code"]]
                base = sum(h) / len(h) if h else float(r["y_pred"])
                rr = dict(r)
                rr["exp"] = a.out_exp
                rr["y_pred"] = (float(r["y_pred"]) - base) if a.mode == "resid" else base
                f.write(json.dumps(rr) + "\n")
                n += 1
            for r in rs:
                hist[r["code"]].append(float(r["y_pred"]))
    print(json.dumps({"src": a.dump, "exp": a.exp, "out": a.out, "rows": n,
                      "codes": len(hist), "dates": len(by_date)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
