#!/usr/bin/env python3
"""no-op 승격/롤백 차단 회귀 테스트 (2026-12-05 실측 사고).

사고: champion_rollback_monitor 가 '직전 챔피언'으로 롤백했는데 그 백업이 현재 챔피언과
바이트 동일이었다. 그런데도 champion_promote 가 백업·기준선 메타 재작성·교체로그 append 를
수행해 (a) 기준선 protocol 이 'val split' 로 덮이고 (b) 틱 증거 신선도 경보가 오탐으로 켜졌다.

검증:
  1) artifact_sig 동일/상이 판정
  2) prev_dir_for_ts — UTC(=컨테이너)·KST(=호스트) 양쪽 이름 해석
  3) swap_is_noop — 레거시 기록(noop 필드 없음)도 ts→prev 해시로 판정
  4) last_real_swap_ts — 마지막이 no-op 이면 그 앞의 실제 교체를 돌려준다
  5) log_champion_swap.main() — no-op 이면 OUT 에 한 줄도 쓰지 않는다
  6) execute_rollback — 대상이 챔피언과 동일하면 docker 를 부르지 않는다
"""
import json
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import _model_artifact as ma  # noqa: E402


def _mk(d, payload):
    os.makedirs(d, exist_ok=True)
    for name in ma.MODEL_FILES:
        with open(os.path.join(d, name), "wb") as f:
            f.write(payload)


def t_sig(base):
    a, b = os.path.join(base, "a"), os.path.join(base, "b")
    _mk(a, b"model-A")
    _mk(b, b"model-A")
    assert ma.artifact_sig(a) == ma.artifact_sig(b)
    _mk(b, b"model-B")
    assert ma.artifact_sig(a) != ma.artifact_sig(b)
    assert ma.artifact_sig(os.path.join(base, "nope")) is None
    print("PASS 1 artifact_sig")


def t_prev_ts(base):
    md = os.path.join(base, "models")
    _mk(os.path.join(md, "champion"), b"A")
    # champion_promote 는 UTC 로 이름을 만든다: 2026-12-05T13:30:27Z == KST 22:30:27
    _mk(os.path.join(md, "champion_prev_20261205-133027"), b"A")
    assert ma.prev_dir_for_ts(md, "2026-12-05T22:30:27+09:00").endswith("20261205-133027")
    assert ma.prev_dir_for_ts(md, "2026-12-05T13:30:27+00:00").endswith("20261205-133027")
    assert ma.prev_dir_for_ts(md, "2026-01-01T00:00:00+09:00") is None
    print("PASS 2 prev_dir_for_ts")


def t_noop_and_last_real(base):
    md = os.path.join(base, "models")
    _mk(os.path.join(md, "champion"), b"A")
    _mk(os.path.join(md, "champion_prev_20261205-133027"), b"A")   # no-op
    _mk(os.path.join(md, "champion_prev_20261127-133054"), b"B")   # 실제 교체
    sw = os.path.join(base, "swaps.jsonl")
    recs = [
        {"ts": "2026-11-27T22:30:54+09:00", "prev_dir": "champion_prev_20261002-024420"},
        {"ts": "2026-12-05T22:30:27+09:00", "prev_dir": "champion_prev_20261002-024420"},
    ]
    with open(sw, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r) + "\n")
    assert ma.swap_is_noop(recs[1], md) is True      # 레거시 기록도 ts→prev 해시로 판정
    assert ma.swap_is_noop(recs[0], md) is False
    assert ma.last_real_swap_ts(sw, md) == "2026-11-27T22:30:54"
    print("PASS 3/4 swap_is_noop·last_real_swap_ts")


def t_log_swap(base):
    import log_champion_swap as L
    md = os.path.join(base, "m2")
    _mk(os.path.join(md, "champion"), b"A")
    _mk(os.path.join(md, "champion_prev_20261205-133027"), b"A")
    out = os.path.join(base, "out.jsonl")
    L.REL, L.OUT = md, out
    with open(os.path.join(md, "champion", "auc.txt"), "w") as f:
        f.write("0.554776")
    assert L.main() == 0
    assert not os.path.exists(out) or os.path.getsize(out) == 0, "no-op 인데 기록됨"
    # 실제 교체면 기록된다
    shutil.rmtree(os.path.join(md, "champion"))
    _mk(os.path.join(md, "champion"), b"B")
    assert L.main() == 0
    assert os.path.getsize(out) > 0
    rec = json.loads(open(out, encoding="utf-8").read().strip().splitlines()[-1])
    assert rec["noop"] is False and rec["prev_dir"] == "champion_prev_20261205-133027", rec
    print("PASS 5 log_champion_swap no-op 스킵")


def t_execute_guard(base):
    import champion_rollback_monitor as M
    md = os.path.join(base, "m3")
    _mk(os.path.join(md, "champion"), b"A")
    _mk(os.path.join(md, "champion_prev_20261002-024420"), b"A")
    old = M.MODELS
    M.MODELS = md
    try:
        r = M.execute_rollback("champion_prev_20261002-024420")
        assert r["ran"] is False and r["status"] == "noop_identical", r
    finally:
        M.MODELS = old
    print("PASS 6 execute_rollback no-op 가드")


def main():
    for fn in (t_sig, t_prev_ts, t_noop_and_last_real, t_log_swap, t_execute_guard):
        base = tempfile.mkdtemp(prefix="noop_")
        try:
            fn(base)
        finally:
            shutil.rmtree(base, ignore_errors=True)
    print("ALL PASS")


if __name__ == "__main__":
    main()
