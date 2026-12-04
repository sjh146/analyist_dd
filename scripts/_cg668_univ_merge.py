#!/usr/bin/env python3
"""CG668 유니버스 A/B 병합기 — 두 스윕 요약(서로 다른 패널)을 **한 요약**으로 합친다.

왜 필요한가: `wf_label_sweep` 은 한 번에 한 패널만 읽는다. 그런데 "유니버스를 바꾸면
로버스트 AUC 가 움직이는가"는 **같은 창·같은 폴드·같은 config** 에서 두 패널을 짝지어야
판정할 수 있다. 구동기(`model_engineer_cycle.py`)는 요약 파일 하나에서 `results[].folds`
를 읽어 짝 Δ·폴드승률을 계산하므로, 여기서 두 요약을 그 형식으로 합쳐 준다.

전제(스크립트가 검증하고 아니면 rc=2):
  · 두 스윕의 실험(config) 이름 집합이 같다 — 다르면 '유니버스' 말고 다른 것도 바뀐 것이다.
  · 두 스윕의 폴드 수가 같다 — 다르면 짝이 성립하지 않는다.
  · 폴드 경계는 각 패널의 날짜격자에서 왼쪽 정렬로 만들어지므로, 두 패널의 날짜 범위가
    같아야 폴드가 같은 구간을 잰다(빌드 시 --days/--end-date 를 동일하게 준다).

출력: {finished_at, results:[{exp, desc, folds:{f1:{mean},...}}], merge_meta:{...}}
"""
import argparse
import json
import os
import sys


def _load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _per_exp(d):
    """wf_label_sweep 요약의 per_exp 를 꺼낸다(구/신 포맷 모두)."""
    pe = d.get("per_exp")
    if isinstance(pe, dict) and pe:
        return pe
    out = {}
    for r in d.get("results", []) or []:
        folds = r.get("folds") or {}
        means = [v.get("mean") for v in folds.values() if isinstance(v, dict)]
        if means:
            out[r.get("exp")] = {"folds": means, "desc": r.get("desc")}
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--a", required=True, help="처리군 스윕 요약(예: 유동성 상위 패널)")
    ap.add_argument("--b", required=True, help="대조군 스윕 요약(예: 현행 패널)")
    ap.add_argument("--tag-a", default="arm")
    ap.add_argument("--tag-b", default="ctl")
    ap.add_argument("--summary-out", required=True)
    ap.add_argument("--copy-a", default=None, help="처리군 원본 요약을 남길 경로(증거 보존)")
    ap.add_argument("--copy-b", default=None, help="대조군 원본 요약을 남길 경로(증거 보존)")
    args = ap.parse_args()

    a, b = _per_exp(_load(args.a)), _per_exp(_load(args.b))
    if not a or not b:
        print(f"실패: per_exp 가 비었다 (a={len(a)}, b={len(b)})")
        return 2
    if set(a) != set(b):
        print(f"실패: 실험 이름 집합이 다르다 — a={sorted(a)} b={sorted(b)}")
        return 2

    results, meta = [], {}
    for name in sorted(a):
        fa, fb = a[name].get("folds") or [], b[name].get("folds") or []
        if not fa or not fb:
            print(f"실패: {name} 폴드 값 없음 (a={fa}, b={fb})")
            return 2
        if len(fa) != len(fb):
            print(f"실패: {name} 폴드 수 다름 (a={len(fa)}, b={len(fb)}) — 짝 불가")
            return 2
        for tag, fr in ((args.tag_a, fa), (args.tag_b, fb)):
            results.append({
                "exp": f"{name}__{tag}",
                "desc": f"[CG668] {name} · 유니버스={tag}",
                "folds": {f"f{i + 1}": {"mean": round(float(m), 4)} for i, m in enumerate(fr)},
            })
        meta[name] = {"n_folds": len(fa),
                      "mean_a": round(sum(fa) / len(fa), 4),
                      "mean_b": round(sum(fb) / len(fb), 4)}
        print(f"{name}: {args.tag_a} {meta[name]['mean_a']:.4f} vs "
              f"{args.tag_b} {meta[name]['mean_b']:.4f} "
              f"(Δ {meta[name]['mean_a'] - meta[name]['mean_b']:+.4f}) · 폴드 {len(fa)}")

    out = {"finished_at": _load(args.a).get("finished_at"),
           "results": results,
           "merge_meta": {"tag_a": args.tag_a, "tag_b": args.tag_b,
                          "source_a": args.a, "source_b": args.b, **meta}}
    with open(args.summary_out, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print(f"병합 요약 → {args.summary_out} (arm {len(results)}개)")
    for src, dst in ((args.a, args.copy_a), (args.b, args.copy_b)):
        if dst:
            with open(src, encoding="utf-8") as fi, open(dst, "w", encoding="utf-8") as fo:
                fo.write(fi.read())
            print(f"보존: {dst}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
