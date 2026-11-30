#!/usr/bin/env python3
"""cg611_veto.py — CG611 하방 분위(α=0.2) **veto** 측정기 (읽기 전용 + 산출물 2개 기록).

무엇: 같은 런의 두 예측 덤프(wf_label_sweep --dump-preds)를 (fold,date,code)로 조인해
  · 대조: 핵심 모델 점수 그대로 top-k
  · 처리: 그날 핵심 모델 풀 안에서 **alpha 점수 하위 f%** 종목을 제외한 top-k
로 다시 고르고, 체결성·수수료를 반영한 순기대(scripts/fillable_topk_expectancy.py)를 짝 비교한다.

왜 이렇게 하나(설계 근거)
  · veto 는 '점수 2개를 쓰는 서빙 계약'이 아니라 **측정**이다 — 여기서는 후보에서 큰 손실
    예측 종목을 빼면 돈이 오르는지만 본다(추론 경로 변경은 별도 승인 대상).
  · 처리는 대조 행을 그대로 두고 **y_pred 만 −1e6 로 낮춰** top-k 밖으로 밀어낸다 → 풀 평균·
    체결성 필터·세션 짝이 완전히 동일해 Δ 가 veto 규칙 하나로 귀속된다.
  · α 점수는 같은 패널·같은 폴드·같은 시드의 다른 arm 이어야 한다(같은 런). 다르면 경고를 찍는다.

사용(컨테이너):
  docker exec stock_xgboost_ml python /app/scripts/cg611_veto.py \
    --core-preds /app/reports/overnight/cg611_preds.jsonl --core-tag CG610_bin_h5 \
    --alpha-preds /app/reports/overnight/cg611_preds.jsonl --alpha-tag CG611_q20_h5 \
    --veto-frac 0.2 --fracs-secondary 0.1,0.3 --k 3,5,10 --stride 5 \
    --out-dir /app/reports/overnight --json-out /app/reports/overnight/cg611_veto_money.json
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from collections import defaultdict

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))


def load_preds(path, tag, need_label=True):
    rows = []
    bad = 0
    seen_tags = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                r = json.loads(line)
            except Exception:
                bad += 1
                continue
            if r.get("exp") != tag:
                if r.get("exp"):
                    seen_tags.add(r.get("exp"))
                continue
            if need_label and r.get("y_true") is None:
                continue
            try:
                rows.append({"fold": int(r.get("fold") or 0), "date": str(r.get("date")),
                             "code": str(r.get("code")), "y_pred": float(r.get("y_pred")),
                             "fwd": (float(r["fwd_ret"]) if r.get("fwd_ret") is not None else float("nan"))})
            except (TypeError, ValueError):
                bad += 1
    return rows, bad, seen_tags


def topk(rows, k):
    """날짜별 y_pred 상위 k (동률은 코드순 — 재현 가능)."""
    if not rows:
        return []
    rows = sorted(rows, key=lambda r: (-r["y_pred"], r["code"]))
    return rows[:k]


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--core-preds", required=True)
    ap.add_argument("--core-tag", required=True)
    ap.add_argument("--alpha-preds", required=True)
    ap.add_argument("--alpha-tag", required=True)
    ap.add_argument("--veto-frac", type=float, default=0.2, help="사전등록 veto 비율(기본 0.2)")
    ap.add_argument("--veto-domain", choices=("pool", "topm"), default="topm",
                    help="pool: 그날 풀 전체에서 alpha 하위 f%% 제외(2026-12-01 스모크에서 veto_rate 0.000 "
                         "= 기계적 무효 확인) · topm: 핵심 점수 상위 M 후보 안에서만 제외(기본, 배포 가능 규칙)")
    ap.add_argument("--candidate-m", type=int, default=20,
                    help="topm 도메인의 후보 수(핵심 점수 상위 M)")
    ap.add_argument("--fracs-secondary", default="", help="참고용 추가 비율(쉼표) — 판정 아님")
    ap.add_argument("--k", default="3,5,10")
    ap.add_argument("--stride", type=int, default=5)
    ap.add_argument("--horizon", type=int, default=5)
    ap.add_argument("--out-dir", default="/app/reports/overnight")
    ap.add_argument("--tag-prefix", default="cg611_veto")
    ap.add_argument("--run-fillable", action="store_true", default=True)
    ap.add_argument("--no-run-fillable", dest="run_fillable", action="store_false")
    ap.add_argument("--json-out", default=None)
    a = ap.parse_args()

    ks = [int(x) for x in str(a.k).split(",") if x.strip()]
    core, bad_c, tags_c = load_preds(a.core_preds, a.core_tag)
    alpha, bad_a, tags_a = load_preds(a.alpha_preds, a.alpha_tag)
    if not core or not alpha:
        print(f"[FAIL] 행 없음 core={len(core)} alpha={len(alpha)} "
              f"(core 태그 후보={sorted(tags_c)[:8]} · alpha 태그 후보={sorted(tags_a)[:8]})",
              file=sys.stderr)
        return 2

    amap = {(r["fold"], r["date"], r["code"]): r["y_pred"] for r in alpha}
    dcore = {(r["fold"], r["date"]) for r in core}
    dalpha = {(r["fold"], r["date"]) for r in alpha}
    same_run = bool(dcore & dalpha) and len(dcore & dalpha) >= 0.5 * len(dcore)

    by_slot = defaultdict(list)
    for r in core:
        by_slot[(r["fold"], r["date"])].append(r)

    missing_alpha = 0
    veto_sets = {}
    for slot, rows in by_slot.items():
        sc = []
        for r in rows:
            v = amap.get((slot[0], slot[1], r["code"]))
            if v is None:
                missing_alpha += 1
            else:
                sc.append(v)
        if len(sc) < 10:
            veto_sets[slot] = None
            continue
        veto_sets[slot] = sc

    os.makedirs(a.out_dir, exist_ok=True)
    fracs = [a.veto_frac] + [float(x) for x in str(a.fracs_secondary).split(",") if x.strip()]
    outs = {}
    mech = {}
    for frac in fracs:
        arm_rows = []
        per_slot_veto = {}
        for slot, rows in by_slot.items():
            sc = veto_sets.get(slot)
            if not sc:
                per_slot_veto[slot] = set()
            else:
                if a.veto_domain == "pool":
                    _pool = rows
                else:
                    _pool = topk(rows, max(a.candidate_m, max(ks)))
                _sc2 = [amap[(slot[0], slot[1], r["code"])] for r in _pool
                        if amap.get((slot[0], slot[1], r["code"])) is not None]
                if len(_sc2) < 5:
                    per_slot_veto[slot] = set()
                    continue
                thr = float(np.quantile(np.asarray(_sc2, dtype=float), frac))
                vs = {r["code"] for r in _pool
                      if amap.get((slot[0], slot[1], r["code"])) is not None
                      and amap[(slot[0], slot[1], r["code"])] <= thr}
                per_slot_veto[slot] = vs
            vs = per_slot_veto[slot]
            for r in rows:
                arm_rows.append({**r, "y_pred": (-1e6 if r["code"] in vs else r["y_pred"])})

        mk = {}
        for k in ks:
            n_v, n_tot = 0, 0
            fv, fk = [], []
            for slot, rows in by_slot.items():
                vs = per_slot_veto[slot]
                for r in topk(rows, k):
                    n_tot += 1
                    if r["code"] in vs:
                        n_v += 1
                        if not np.isnan(r["fwd"]):
                            fv.append(r["fwd"])
                    elif not np.isnan(r["fwd"]):
                        fk.append(r["fwd"])
            mk[f"k{k}"] = {
                "n_topk": n_tot, "n_vetoed": n_v,
                "veto_rate": round(n_v / n_tot, 4) if n_tot else None,
                "fwd_vetoed_pct": (round(100 * float(np.mean(fv)), 3) if fv else None),
                "fwd_kept_pct": (round(100 * float(np.mean(fk)), 3) if fk else None),
                "n_vetoed_fwd": len(fv), "n_kept_fwd": len(fk),
            }
        mech[f"{frac}"] = mk

        ctl_path = os.path.join(a.out_dir, f"{a.tag_prefix}_ctl_{int(frac*100)}.jsonl")
        arm_path = os.path.join(a.out_dir, f"{a.tag_prefix}_arm_{int(frac*100)}.jsonl")
        def dump(path, rows, tag):
            with open(path, "w", encoding="utf-8") as f:
                for r in rows:
                    f.write(json.dumps({"exp": tag, "fold": r["fold"], "date": r["date"],
                                        "code": r["code"], "y_true": 0,
                                        "y_pred": r["y_pred"],
                                        "fwd_ret": (None if np.isnan(r["fwd"]) else r["fwd"])},
                                       ensure_ascii=False) + "\n")
        dump(ctl_path, core, a.core_tag)
        dump(arm_path, arm_rows, a.core_tag)

        money = None
        if a.run_fillable:
            mout = os.path.join(a.out_dir, f"{a.tag_prefix}_money_{int(frac*100)}.json")
            cmd = [sys.executable, os.path.join(HERE, "fillable_topk_expectancy.py"),
                   "--arm-jsonl", arm_path, "--arm-tag", a.core_tag,
                   "--control-jsonl", ctl_path, "--control-tag", a.core_tag,
                   "--k", a.k, "--stride", str(a.stride), "--horizon", str(a.horizon),
                   "--json-out", mout]
            print("[run]", " ".join(cmd), flush=True)
            rc = subprocess.call(cmd)
            if rc == 0 and os.path.exists(mout):
                with open(mout, encoding="utf-8") as f:
                    money = json.load(f)
        outs[str(frac)] = {"arm_jsonl": arm_path, "control_jsonl": ctl_path,
                           "money": money, "mechanism": mk}

    res = {
        "metric_name": "cg611_veto",
        "core_tag": a.core_tag, "alpha_tag": a.alpha_tag,
        "veto_frac_registered": a.veto_frac, "secondary_fracs": fracs[1:],
        "veto_domain": a.veto_domain, "candidate_m": a.candidate_m,
        "k": ks, "stride": a.stride, "horizon": a.horizon,
        "rows_core": len(core), "rows_alpha": len(alpha),
        "bad_lines": {"core": bad_c, "alpha": bad_a},
        "same_run_slots_overlap": same_run,
        "n_slots": len(by_slot), "missing_alpha_rows": missing_alpha,
        "mechanism": mech, "outputs": {k: {kk: vv for kk, vv in v.items() if kk != "money"}
                                       for k, v in outs.items()},
    }
    prim = outs[str(a.veto_frac)]["money"]
    if prim:
        final = dict(prim)
        final["veto"] = {"frac": a.veto_frac, "alpha_tag": a.alpha_tag,
                         "core_tag": a.core_tag, "mechanism": mech[str(a.veto_frac)],
                         "same_run": same_run, "missing_alpha_rows": missing_alpha,
                         "secondary_fracs": {str(f): ((outs[str(f)].get("money") or {})
                                             .get("conditions", {}).get("fillable", {}).get("k", {}))
                                             for f in fracs[1:]}}
        out = a.json_out or os.path.join(a.out_dir, "cg611_veto_money.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(final, f, ensure_ascii=False)
        res["json_out"] = out
        print(f"[ok] {out}")
        _c = (final.get("conditions") or {}).get("fillable", {}).get("k") or {}
        for k in ks:
            p = (_c.get(str(k)) or {}).get("paired") or {}
            print(f"  k={k} arm {((_c.get(str(k)) or {}).get('arm') or {}).get('mean')} "
                  f"ctl {((_c.get(str(k)) or {}).get('control') or {}).get('mean')} "
                  f"Δ {p.get('delta_mean')} (t {p.get('t')})")
    else:
        out = os.path.join(a.out_dir, "cg611_veto_summary.json")
        with open(out, "w", encoding="utf-8") as f:
            json.dump(res, f, ensure_ascii=False)
        print(f"[warn] fillable 산출물 없음 → {out}")

    with open(os.path.join(a.out_dir, "cg611_veto_mechanism.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
