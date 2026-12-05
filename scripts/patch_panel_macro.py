#!/usr/bin/env python3
"""patch_panel_macro — 패널의 거시(macro) 열을 **수리된 macro_features** 값으로 as-of 덮어쓴다.

WHY (XR63 실측 2026-12-05): PPI 원천이 2026-08 에 동결돼 `ppi_yoy` 가 두 달 낡았고,
그 피처는 배포 챔피언 gain 4위(3.80%)다. 원천·macro_features 는 2026-10 까지 수리됐지만
생산 패널(panel_prod200_v6o_mho, 2026-11-29 빌드)은 **수리 전 값**을 그대로 들고 있다
(실측: 패널 2026-11-17 ppi_yoy=6.8667 vs 수리된 DB 2026-11-25=7.2102).
전체 재빌드(수십 시간) 없이 같은 행·같은 다른 열 위에서 이 열만 바꿔 A/B 하기 위한 도구다.

규율
- 대상 열만 덮어쓴다. 나머지 열은 **바이트 동일**을 저장 후 재독해로 검증한다.
- 날짜 키는 패널 `dates`(YYYY-MM-DD), 값은 macro_features 의 같은 trade_date 행.
- DB 에 없는 날짜는 **원본 유지**(0/NaN 대체 금지) + 건수를 보고한다.
- --out == --panel 이면 exit 2. 패널에 대상 열이 없으면 exit 4.

사용 (호스트, cwd=리포 루트):
    python3 scripts/patch_panel_macro.py --panel data/panels/x.npz --out data/panels/x_macofix.npz \
        --cols ppi_yoy cpi_yoy
"""
import argparse
import os
import sys

import numpy as np
import psycopg2

PG = dict(host=os.environ.get("POSTGRES_HOST", "127.0.0.1"),
          port=int(os.environ.get("POSTGRES_PORT", "5434")),
          dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
          user=os.environ.get("POSTGRES_USER", "stock_user"),
          password=os.environ.get("POSTGRES_PASSWORD", ""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--panel", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--cols", nargs="+", default=["ppi_yoy", "cpi_yoy"])
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args()
    if os.path.abspath(a.panel) == os.path.abspath(a.out):
        print("거부: --out 이 원본과 같다(덮어쓰기 금지)"); sys.exit(2)

    p = np.load(a.panel, allow_pickle=True)
    names = [str(x) for x in p["feature_names"]]
    X = np.array(p["X"], copy=True)
    dates = [str(d) for d in p["dates"]]
    miss = [c for c in a.cols if c not in names]
    if miss:
        print("거부: 패널에 없는 열 %s" % miss); sys.exit(4)
    idx = {c: names.index(c) for c in a.cols}

    conn = psycopg2.connect(**PG)
    cur = conn.cursor()
    cur.execute("SELECT trade_date::text, %s FROM macro_features" % ", ".join(a.cols))
    db = {}
    for row in cur.fetchall():
        db[row[0]] = [None if v is None else float(v) for v in row[1:]]
    print("DB macro_features 행 %d · 패널 날짜 %d" % (len(db), len(set(dates))))

    changed = {c: 0 for c in a.cols}
    nodate = 0
    bydate = {}
    for j, d in enumerate(dates):
        bydate.setdefault(d, []).append(j)
    for d, rows in bydate.items():
        vals = db.get(d)
        if vals is None:
            nodate += 1
            continue
        for c, v in zip(a.cols, vals):
            if v is None:
                continue
            j = idx[c]
            old = X[rows, j]
            if not np.allclose(old, v, atol=1e-9):
                changed[c] += len(rows)
            X[rows, j] = v
    print("날짜 %d개 중 DB 결측 %d · 변경 셀 %s" % (len(bydate), nodate, changed))
    if a.dry_run:
        print("dry-run 종료"); return

    out = dict(p)
    out["X"] = X
    np.savez_compressed(a.out, **out)

    # 자기검증: 재독해 → 행수 동일 · 대상 외 열 바이트 동일
    q = np.load(a.out, allow_pickle=True)
    assert q["X"].shape == X.shape, "행수/열수 불일치"
    keep = [i for i, n in enumerate(names) if n not in idx]
    ok = np.array_equal(np.asarray(p["X"])[:, keep], np.asarray(q["X"])[:, keep], equal_nan=True)
    print("재독해 행수 %s · 대상 외 열 바이트 동일 %s" % (q["X"].shape, ok))
    for c in a.cols:
        print("  %-10s 전=%s 후=%s" % (c, np.unique(np.asarray(p["X"])[:, idx[c]])[:3],
                                      np.unique(np.asarray(q["X"])[:, idx[c]])[-3:]))
    if not ok:
        print("실패: 대상 외 열이 바뀌었다"); sys.exit(5)
    print("OK →", a.out)


if __name__ == "__main__":
    main()
