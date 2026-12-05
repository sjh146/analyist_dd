"""모델 아티팩트 지문·백업 해석 공용 헬퍼 (no-op 승격/롤백 차단).

WHY(실측 2026-12-05 22:30): champion_rollback_monitor 가 '직전 챔피언'으로 롤백했는데
그 백업(champion_prev_20261002-024420)이 현재 챔피언과 **바이트 동일**이었다
(md5 xgboost e8d1955d… 동일). 그런데도 champion_promote 가
① champion_prev_<ts> 백업 생성 ② champion/robust_auc.json 재작성(protocol 이
'val split on candidate' 로 덮임) ③ champion_swaps.jsonl append 를 수행했다.
결과: (a) 승격 기준선 메타의 프로토콜이 조용히 바뀌고 (b) 틱의 '증거가 최근 승격보다
오래됨' 경보가 오탐으로 켜진다. 롤백 판정(순기대 차 ≤ -0.2%p)은 5세션마다 같은 결론을
내므로 같은 no-op 이 무한 반복되는 구조였다.

그래서 '아티팩트가 같은가'를 한 곳에서 판정한다. 임계값·게이트 의미는 건드리지 않는다.
"""
from __future__ import annotations

import datetime as dt
import glob
import hashlib
import json
import os

MODEL_FILES = ("xgboost_model.pkl", "lightgbm_model.pkl", "catboost_model.pkl")


def artifact_sig(d):
    """모델 3종의 내용 지문(sha256). 파일이 하나도 없으면 None."""
    if not d or not os.path.isdir(d):
        return None
    h = hashlib.sha256()
    found = False
    for name in MODEL_FILES:
        p = os.path.join(d, name)
        if not os.path.exists(p):
            continue
        found = True
        h.update(name.encode())
        with open(p, "rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
    return h.hexdigest() if found else None


def prev_dirs(models_dir):
    """champion_prev_* 를 **이름(=생성 시각)** 순으로. mtime 은 copytree 가 보존해 못 믿는다."""
    return sorted(glob.glob(os.path.join(models_dir, "champion_prev_*")),
                  key=lambda p: os.path.basename(p))


def latest_prev(models_dir):
    ds = prev_dirs(models_dir)
    return ds[-1] if ds else None


def prev_dir_for_ts(models_dir, ts):
    """스왑 ts → 그 승격이 만든 champion_prev_<ts>.

    champion_promote 는 컨테이너(UTC)에서 datetime.now() 로 이름을 만든다. 호스트가 KST 라
    두 시간대를 모두 시도한다. 못 찾으면 None.
    """
    try:
        t = dt.datetime.fromisoformat(str(ts).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    cands = []
    if t.tzinfo is None:
        cands.append(t)
    else:
        cands.append(t.astimezone(dt.timezone.utc))
        cands.append(t.astimezone())
    for c in cands:
        d = os.path.join(models_dir, "champion_prev_" + c.strftime("%Y%m%d-%H%M%S"))
        if os.path.isdir(d):
            return d
    return None


def swap_is_noop(rec, models_dir):
    """이 스왑 기록이 아티팩트 무변경(no-op)인가. True/False, 판정 불가면 None."""
    if rec.get("noop") is True:
        return True
    if rec.get("noop") is False:
        return False
    prev = prev_dir_for_ts(models_dir, rec.get("ts"))
    if prev is None:
        pd = rec.get("prev_dir")
        prev = os.path.join(models_dir, pd) if pd else None
    if not prev or not os.path.isdir(prev):
        return None
    a, b = artifact_sig(os.path.join(models_dir, "champion")), artifact_sig(prev)
    if a is None or b is None:
        return None
    return a == b


def last_real_swap_ts(swaps_path, models_dir):
    """아티팩트가 실제로 바뀐 마지막 스왑의 ts. no-op 스왑은 건너뛴다."""
    try:
        with open(swaps_path, encoding="utf-8") as f:
            recs = [json.loads(line) for line in f if line.strip()]
    except (OSError, json.JSONDecodeError):
        return ""
    for rec in reversed(recs):
        ts = str(rec.get("ts") or "")[:19]
        if not ts:
            continue
        if swap_is_noop(rec, models_dir) is True:
            continue
        return ts
    return ""


if __name__ == "__main__":  # 수동 확인용
    import sys
    md = sys.argv[1] if len(sys.argv) > 1 else "services/xgboost-ml/app/models"
    print("champion sig:", artifact_sig(os.path.join(md, "champion")))
    print("latest prev :", latest_prev(md))
    sw = sys.argv[2] if len(sys.argv) > 2 else "data/reports/champion_swaps.jsonl"
    print("last real swap ts:", last_real_swap_ts(sw, md))
