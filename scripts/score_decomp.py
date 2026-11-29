#!/usr/bin/env python3
"""CG592 — 모델 점수의 '정적 종목 정체성(id)' vs '시점간 잔차(resid)' 분해.

WHY (2026-11-30, 엔지니어 자율)
- 북극성(로버스트 AUC +0.02)이 23사이클 연속 미달이고, 조정 축(변환·HP·유니버스·라벨·가중·창)은
  실측 상한 +0.011 로 닫혔다. 새 레버를 요청하기 전에 **남은 AUC 가 어디서 오는지**를 분해한다.
- 질문: 배포 점수의 날짜별 횡단면 AUC 중 정적 종목 성분(그 종목의 과거 점수 평균)이 설명하는 몫은?
  · id 성분만으로 AUC 가 거의 전부 나오면 → 모델은 사실상 '정적 우량주 순위'이고, 정적 재무 피처를
    더 넣는 어떤 시도도 AUC 를 못 올린다(이후 레버는 '시점간 정보'만 가능).
  · resid 성분이 유의하면 → 날짜별 정보가 살아 있으므로 시점 피처 축이 남아 있다.
- 누수 방지: 종목 평균은 **expanding(그 날짜 이전 날짜들만)** 으로 계산한다. 미래 점수를 쓰지 않는다.

라벨/AUC: 날짜별 횡단면 AUC 평균(pooled 아님) — 프로토콜과 동일.
"""
from __future__ import annotations

import argparse
import json
import statistics
from collections import defaultdict


def _rank_auc(scores, ys):
    n1 = sum(ys)
    n0 = len(ys) - n1
    if n1 == 0 or n0 == 0:
        return None
    order = sorted(range(len(scores)), key=lambda i: scores[i])
    ranks = [0.0] * len(scores)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and scores[order[j + 1]] == scores[order[i]]:
            j += 1
        avg = (i + 1 + j + 1) / 2.0
        for k in range(i, j + 1):
            ranks[order[k]] = avg
        i = j + 1
    sp = sum(ranks[i] for i in range(len(scores)) if ys[i] == 1)
    return (sp - n1 * (n1 + 1) / 2.0) / (n1 * n0)


def _agg(v):
    if not v:
        return None
    m = sum(v) / len(v)
    sd = statistics.stdev(v) if len(v) > 1 else 0.0
    t = (m - 0.5) / (sd / len(v) ** 0.5) if sd > 0 else 0.0
    return {"mean": round(m, 4), "std": round(sd, 4), "n_dates": len(v),
            "t_vs_0.5": round(t, 2),
            "pos": sum(1 for x in v if x > 0.5)}


def decomp(path, exp, warmup=20, per_fold=False, permute=False, seed=7):
    import random as _random
    rng = _random.Random(seed)
    rows = []
    with open(path) as f:
        for line in f:
            d = json.loads(line)
            if d.get("exp") == exp and d.get("y_true") is not None and d.get("y_pred") is not None:
                rows.append(d)
    if not rows:
        raise SystemExit(f"exp 없음: {exp}")
    by_date = defaultdict(list)
    for r in rows:
        by_date[r["date"]].append(r)
    dates = sorted(by_date)
    hist = defaultdict(list)
    a_full, a_id, a_res = [], [], []
    fold_of_date = {}
    for di, dt in enumerate(dates):
        rs = by_date[dt]
        ys = [int(r["y_true"]) for r in rs]
        if permute:
            rng.shuffle(ys)
        full = [float(r["y_pred"]) for r in rs]
        idm = []
        for r in rs:
            h = hist[r["code"]]
            idm.append(sum(h) / len(h) if h else 0.5)
        res = [f - i for f, i in zip(full, idm)]
        done = di >= warmup and len({r["code"] for r in rs} & set(hist)) >= 5
        if done:
            fold_of_date[dt] = rs[0].get("fold")
            for key, sc, acc in (("full", full, a_full), ("id", idm, a_id), ("resid", res, a_res)):
                a = _rank_auc(sc, ys)
                if a is not None:
                    acc.append(a)
        for r in rs:
            hist[r["code"]].append(float(r["y_pred"]))
    out = {"exp": exp, "path": path, "n_dates_scored": len(a_full),
           "warmup_dates": warmup,
           "full": _agg(a_full), "id": _agg(a_id), "resid": _agg(a_res)}
    if a_full and a_res:
        mf, mr = out["full"]["mean"], out["resid"]["mean"]
        mi = out["id"]["mean"]
        out["share_id"] = round((mi - 0.5) / (mf - 0.5), 4) if mf != 0.5 else None
        out["share_resid"] = round((mr - 0.5) / (mf - 0.5), 4) if mf != 0.5 else None
    if per_fold:
        fd = defaultdict(lambda: {"full": [], "id": [], "resid": []})
        for idx, dt in enumerate(sorted(fold_of_date)):
            f = fold_of_date[dt]
            if idx < len(a_full):
                fd[f]["full"].append(a_full[idx])
                fd[f]["id"].append(a_id[idx])
                fd[f]["resid"].append(a_res[idx])
        out["by_fold"] = {str(k): {kk: (round(sum(vv) / len(vv), 4) if vv else None) for kk, vv in v.items()}
                          for k, v in sorted(fd.items(), key=lambda x: (x[0] is None, x[0]))}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dump", required=True)
    ap.add_argument("--exp", action="append", required=True)
    ap.add_argument("--warmup", type=int, default=20)
    ap.add_argument("--by-fold", action="store_true")
    ap.add_argument("--permute", action="store_true", help="날짜내 라벨 순열 = 계측기 널 바닥")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--json-out")
    a = ap.parse_args()
    res = {"dumps": a.dump, "arms": [decomp(a.dump, e, a.warmup, a.by_fold, a.permute, a.seed) for e in a.exp]}
    txt = json.dumps(res, ensure_ascii=False, indent=1)
    print(txt)
    if a.json_out:
        with open(a.json_out, "w") as f:
            f.write(txt)


if __name__ == "__main__":
    main()
