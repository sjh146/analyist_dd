#!/usr/bin/env python3
"""cg613_forward_decomp.py — 전방 성적표 h5 음수의 원인 분해(읽기 전용).

입력은 forward_scorecard.py 가 이미 쓰는 요약 JSON 하나뿐이다(재학습·DB 조회 없음).
h1(Δ+0.38%p·t 0.60)과 h5(Δ−1.76%p·t −1.89)가 같은 신호인데 부호가 갈리는 이유를
세 축으로 나눠 본다: ① 소수 날짜 지배 ② 판본혼합(champ vs v1.0) ③ 점수 분위 단조성.

사용:
  python3 scripts/cg613_forward_decomp.py --json-out data/reports/overnight/cg613_forward_decomp.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import statistics


def _t(xs):
    n = len(xs)
    if n < 2:
        return float("nan")
    sd = statistics.pstdev(xs)
    if sd == 0:
        return float("nan")
    return (statistics.mean(xs)) / (sd / math.sqrt(n))


def _stats(xs):
    if not xs:
        return {"n": 0}
    return {"n": len(xs), "mean": round(statistics.mean(xs), 4),
            "sd": round(statistics.pstdev(xs), 4), "t": round(_t(xs), 3),
            "pos": sum(1 for x in xs if x > 0), "min": round(min(xs), 3),
            "max": round(max(xs), 3)}


def leave_out(dates, deltas, k):
    order = sorted(range(len(deltas)), key=lambda i: deltas[i])
    drop_idx = set(order[:k]) if k > 0 else set()
    keep = [deltas[i] for i in range(len(deltas)) if i not in drop_idx]
    dropped = [{"date": dates[i], "delta_pct": deltas[i]} for i in sorted(drop_idx)]
    return _stats(keep), dropped


def horizon(block, dates, versions):
    money = block.get("money") or {}
    deltas = [float(x) for x in (money.get("date_deltas_pct") or [])]
    n = min(len(deltas), len(dates))
    deltas, dates = deltas[:n], dates[:n]
    out = {"n_dates": n, "overall": _stats(deltas),
           "topk_net_mean_pct": money.get("topk_net_mean_pct"),
           "pool_net_mean_pct": money.get("pool_net_mean_pct"),
           "split_half_pct": money.get("split_half_pct"),
           "pos_dates": money.get("topk_pos_dates")}
    if n:
        total = sum(deltas)
        worst2 = sorted(range(n), key=lambda i: deltas[i])[:2]
        out["worst2_share_of_abs_sum"] = round(
            sum(abs(deltas[i]) for i in worst2) / max(1e-9, sum(abs(x) for x in deltas)), 3)
        out["sum_pct"] = round(total, 3)
    for k in (1, 2, 3):
        st, dropped = leave_out(dates, deltas, k)
        out[f"drop_worst{k}"] = {"stats": st, "dropped": dropped,
                                 "half_recovered": (abs(st.get("mean", 0)) <= 0.5 * abs(out["overall"].get("mean", 1)) 
                                                    if out["overall"].get("mean") else None)}
    st, raised = leave_out(dates, deltas, -1)
    out["by_version"] = (block.get("by_version") or {})
    champ = {k: v for k, v in out["by_version"].items() if str(k).startswith("champ")}
    out["champ_only"] = champ
    if len(champ) == 1:
        v = next(iter(champ.values()))
        out["champ_only_flip"] = (v.get("delta_mean_pct") is not None
                                  and out["overall"].get("mean") is not None
                                  and (v.get("delta_mean_pct") > 0) != (out["overall"]["mean"] > 0))
    q = block.get("quintiles") or {}
    out["quintiles"] = {"buckets_pct": q.get("bucket_net_mean_pct"),
                        "top_minus_bottom_pct": q.get("q_top_minus_q_bottom_pct"),
                        "t": q.get("t"), "monotone_date_frac": q.get("monotone_date_frac")}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scorecard", default=None)
    ap.add_argument("--json-out", default="data/reports/overnight/cg613_forward_decomp.json")
    a = ap.parse_args()
    cand = [a.scorecard] if a.scorecard else [
        "services/xgboost-ml/reports/overnight/forward_scorecard.json",
        "/app/reports/overnight/forward_scorecard.json"]
    path = next((p for p in cand if p and os.path.exists(p)), None)
    if not path:
        raise SystemExit(f"scorecard 없음: {cand}")
    with open(path, encoding="utf-8") as f:
        d = json.load(f)
    res = {"source": path, "generated_at": d.get("generated_at"),
           "model_versions": d.get("model_versions"),
           "fee_roundtrip_pct": d.get("fee_roundtrip_pct"), "horizons": {}}
    for hname, block in (d.get("result") or {}).items():
        dates = [str(x) for x in (block.get("dates") or [])]
        versions = block.get("date_versions") or {}
        res["horizons"][hname] = horizon(block, dates, versions)
        res["horizons"][hname]["date_versions"] = versions
        res["horizons"][hname]["daily_auc_mean"] = block.get("daily_auc_mean")
        res["horizons"][hname]["pooled_auc"] = block.get("pooled_auc")

    h5 = res["horizons"].get("h5") or {}
    h1 = res["horizons"].get("h1") or {}
    findings = []
    mean5 = (h5.get("overall") or {}).get("mean")
    if mean5 is not None and mean5 < 0:
        s1, s2, s3 = (h5.get("drop_worst1") or {}).get("stats", {}), (h5.get("drop_worst2") or {}).get("stats", {}), (h5.get("drop_worst3") or {}).get("stats", {})
        findings.append({
            "rule": "①소수 날짜 지배",
            "value": {"drop1_mean": s1.get("mean"), "drop2_mean": s2.get("mean"),
                      "drop3_mean": s3.get("mean"), "worst2_share": h5.get("worst2_share_of_abs_sum")},
            "met": bool(h5.get("drop_worst2", {}).get("half_recovered"))})
    findings.append({"rule": "②판본혼합 오염",
                     "value": {k: v.get("delta_mean_pct") for k, v in (h5.get("champ_only") or {}).items()},
                     "met": bool(h5.get("champ_only_flip"))})
    q5 = h5.get("quintiles") or {}
    findings.append({"rule": "③점수 단조성",
                     "value": {"monotone_date_frac": q5.get("monotone_date_frac"),
                               "top_minus_bottom_pct": q5.get("top_minus_bottom_pct")},
                     "met": bool((q5.get("monotone_date_frac") or 0) >= 0.5)})
    res["findings_h5"] = findings
    res["h1_h5_sign_gap"] = {"h1_delta": (h1.get("overall") or {}).get("mean"),
                             "h5_delta": mean5,
                             "h1_t": (h1.get("overall") or {}).get("t"),
                             "h5_t": (h5.get("overall") or {}).get("t")}
    os.makedirs(os.path.dirname(a.json_out) or ".", exist_ok=True)
    with open(a.json_out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print(f"[ok] {a.json_out}")
    print("h1", res["h1_h5_sign_gap"]["h1_delta"], "t", res["h1_h5_sign_gap"]["h1_t"])
    print("h5", res["h1_h5_sign_gap"]["h5_delta"], "t", res["h1_h5_sign_gap"]["h5_t"])
    for f_ in findings:
        print(" ", f_["rule"], "met" if f_["met"] else "not-met", f_["value"])
    print("  h5 drop1/2/3:", (h5.get("drop_worst1") or {}).get("stats", {}).get("mean"),
          (h5.get("drop_worst2") or {}).get("stats", {}).get("mean"),
          (h5.get("drop_worst3") or {}).get("stats", {}).get("mean"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
