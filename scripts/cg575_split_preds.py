#!/usr/bin/env python3
"""CG575 — wf_label_sweep --dump-preds 결과를 arm 별 jsonl 로 쪼갠다.

왜: `--dump-preds` 는 **한 실행의 모든 arm 을 한 파일**에 쓰고(각 행에 "exp" 태그),
    돈 지표 도구 `fillable_topk_expectancy.py` 는 arm/control 을 **파일 단위**로 받는다.
    두 arm 을 같은 런에서 돌려야 폴드·시드·행 도메인이 같아지므로(짝 비교 요건),
    한 파일을 exp 로 분할한다.

사용: python3 scripts/cg575_split_preds.py [--src ...] [--outdir scripts]
출력: <outdir>/_cg575_<exp>.jsonl  (arm·control 이름은 실행 후 ls 로 확인)
"""
import json
import os
import sys
import argparse
from collections import defaultdict


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", default="scripts/_cg575_preds.jsonl")
    ap.add_argument("--outdir", default="scripts")
    ap.add_argument("--prefix", default="_cg575", help="출력 파일 접두어(_cg575 → _cg575_<exp>.jsonl)")
    a = ap.parse_args()

    if not os.path.exists(a.src):
        print(f"원본 없음: {a.src}", file=sys.stderr)
        return 2
    by = defaultdict(list)
    with open(a.src, encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            r = json.loads(line)
            by[str(r.get("exp"))].append(line)
    if not by:
        print("빈 덤프 — 분할할 행이 없다", file=sys.stderr)
        return 2
    for exp, rows in by.items():
        p = os.path.join(a.outdir, f"{a.prefix}_{exp}.jsonl")
        with open(p, "w", encoding="utf-8") as f:
            f.write("\n".join(rows) + "\n")
        print(f"{p} rows={len(rows)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
