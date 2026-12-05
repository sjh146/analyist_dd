"""Guarded champion promotion (challenger → champion).

WHY: the nightly pipeline used to run scripts/train_quick.py, which trained a
10-stock ensemble and wrote it straight into ``app/models/champion`` — any run
silently replaced the model that live swing/close screener inference reads.
There was no comparison against the incumbent, so a degenerate model (val AUC
0.43-0.50, near-constant all-DOWN probabilities) could become the champion.

FIX: retrain writes to a candidate directory, and this module decides whether to
promote. Promotion requires (a) every artifact to be present, (b) candidate's
comparable metric >= ``--min-auc``, and (c) that metric >= incumbent baseline +
``--min-improvement``. Otherwise the incumbent stays and the reason is logged.
The previous champion is preserved as ``champion_prev_<ts>`` (last 3 kept).

ROBUST BASELINE (2026-09-24): 단일 시드 ``auc.txt`` 는 운값이라 비교 기준으로 쓰면
승격이 잠긴다(실측: 같은 코드·같은 데이터로 0.4365 / 0.5790 / 0.6131 이 나왔다.
현 챔피언 auc.txt = 0.6131 이 그대로 비교 기준이 되어, walk-forward 0.54~0.58 인
개선 후보가 영원히 승격되지 않았다). 그래서
  * 후보 지표는 ``auc_mean``(다중 시드 평균)이 있으면 그것, 없으면 ``ensemble_auc``.
  * 챔피언 기준선은 ``champion/robust_auc.json``(승격 시 기록)이 있으면 그 값,
    없으면(레거시) ``min(auc.txt, --legacy-baseline-cap)`` — 즉 운값은 상한까지만 인정.
  * 승격 시 ``robust_auc.json`` 을 챔피언 디렉터리에 기록해 다음 비교를 동일 기준으로 한다.

Usage (in the xgboost-ml container, cwd ``/app``):
    python -m app.training.champion_promote \
        --candidate app/models/champion_cand \
        --champion app/models/champion \
        --min-auc 0.55 --summary-out app/reports/ml_result.json
"""

import argparse
import glob
import hashlib
import json
import logging
import os
import shutil
from datetime import datetime
from typing import Dict, List, Optional

logger = logging.getLogger(__name__)

MODEL_FILES = ("xgboost_model.pkl", "lightgbm_model.pkl", "catboost_model.pkl")
CONTRACT_FILES = ("feature_names.json", "auc.txt")
KEEP_BACKUPS = 3

# 라이브 스코어 게이트 토큰 (MT116 재발 방지) — 호스트 게이트와 컨테이너가 같은 경로를 본다.
#   호스트: <repo>/services/xgboost-ml/app/models/promote_live_score_gate.json
#   컨테이너: /app/app/models/promote_live_score_gate.json  (services/xgboost-ml -> /app 바인드)
_ML_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
LIVE_SCORE_GATE_PATH = os.environ.get(
    "PROMOTE_LIVE_SCORE_GATE",
    os.path.join(_ML_ROOT, "app", "models", "promote_live_score_gate.json"))
LIVE_SCORE_GATE_TTL_H = float(os.environ.get("PROMOTE_LIVE_SCORE_TTL_H", "6"))


def _artifact_sig(d: str) -> Optional[str]:
    """모델 3종 내용 지문. 파일이 없으면 None.

    WHY(2026-12-05 22:30 실측): 롤백 감시가 '직전 챔피언'으로 되돌렸는데 그 백업이 현재
    챔피언과 **바이트 동일**이었다(md5 e8d1955d…). 그런데도 승격 경로가 백업 생성 +
    `champion/robust_auc.json` 재작성(protocol 이 'val split' 로 덮임) + 교체로그 append 를
    수행해 기준선 메타데이터가 조용히 바뀌었다. 아티팩트가 같으면 '승격'이 아니다.
    """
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


def _read_live_score_gate(candidate_dir: str) -> Dict:
    """라이브 스코어 게이트 토큰 판정 → {"ok": bool, "why": str, "token": dict|None}.

    WHY (2026-10-01 실측, MT116): val AUC 는 **순위** 지표일 뿐 '배포된 스코어가 소비자 문턱을
    넘는가'를 보장하지 않는다. 199피처 후보가 val AUC 0.5548 로 승격됐지만 배포 스코어 최대
    0.4733(문턱 0.55 초과 0건) → 소비자(트레이더)가 배치를 거부해 **3세션 무진입**이 됐다.
    생산 파이프라인은 호스트 게이트(scripts/gate_promote_live_score.py)를 먼저 돌리도록 배선돼
    있지만, 다른 호출자(역할 틱·수동 승격·도구)는 그 검사를 건너뛸 수 있다 — 공유 초크포인트인
    여기서 토큰을 요구해 **모든 경로**를 같은 문에 세운다.
    """
    path = LIVE_SCORE_GATE_PATH
    if os.environ.get("PROMOTE_LIVE_SCORE_ENFORCE", "1") == "0":
        return {"ok": True, "why": "enforce=0(비상 우회)", "token": None}
    if not os.path.exists(path):
        return {"ok": False, "why": f"라이브 스코어 게이트 기록 없음({path}) — "
                                    f"scripts/gate_promote_live_score.py 를 먼저 실행하라",
                "token": None}
    try:
        with open(path, encoding="utf-8") as f:
            token = json.load(f)
    except (OSError, ValueError) as e:
        return {"ok": False, "why": f"토큰 파싱 실패({e!r})", "token": None}
    # 후보 일치: 경로가 다를 수 있어(호스트 절대경로 vs 컨테이너 경로) basename 으로 맞춘다.
    want = os.path.basename(os.path.normpath(candidate_dir))
    got = os.path.basename(os.path.normpath(str(token.get("candidate", ""))))
    if want and got and want != got:
        return {"ok": False, "why": f"토큰은 다른 후보({got})용 — 이 후보({want}) 검사가 아니다",
                "token": token}
    ts_raw = token.get("ts") or token.get("recorded_at")
    try:
        ts = datetime.fromisoformat(str(ts_raw))
    except (TypeError, ValueError):
        return {"ok": False, "why": f"토큰 시각 불명({ts_raw!r})", "token": token}
    age_h = (datetime.now() - ts).total_seconds() / 3600.0
    if age_h > LIVE_SCORE_GATE_TTL_H:
        return {"ok": False, "why": f"토큰이 오래됐다({age_h:.1f}h > {LIVE_SCORE_GATE_TTL_H}h)",
                "token": token}
    status = str(token.get("status", ""))
    if status != "passed":
        return {"ok": False,
                "why": f"게이트 판정이 passed 가 아니다(status={status}, "
                       f"{str(token.get('detail') or token.get('reason'))[:120]})",
                "token": token}
    return {"ok": True, "why": f"게이트 통과({age_h:.1f}h 전, "
                               f"{str(token.get('detail'))[:80]})", "token": token}


def _read_robust_oos(candidate_dir: str):
    """후보의 **다중 폴드 OOS 지표**(`robust_oos.json`)가 있으면 읽는다.

    WHY (2026-10-02 실측, `scripts/model_metric_protocol_audit.py`): 8개 모델을 같은 조건에서
    채점했더니 단일 분할 val AUC 와 다중 폴드 크로스섹션 AUC 의 순위 상관이 **스피어만 −0.81**
    (= 거의 반대 순위)이었다. 즉 지금 게이트가 쓰는 단일 분할 숫자로 승격하면 **OOS 최악을 고른다**.
    실증: CG9 단일분할 0.6173(2위)/다중폴드 0.4624(7위), scratch_ctl 단일분할 0.4159(꼴찌)/
    다중폴드 0.5199(1위). 그래서 '다중 폴드 지표가 있으면 그것으로 비교'하는 길을 열어 둔다.
    기본은 종전 동작(단일 분할)이고, `PROMOTE_REQUIRE_ROBUST=1` 로 정책을 켠다.
    """
    path = os.path.join(candidate_dir, "robust_oos.json")
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        val = float(data.get("robust_auc"))
        rec = {"value": val, "metric": str(data.get("metric") or "robust_auc"),
               "protocol": str(data.get("protocol") or "")[:160],
               "source": os.path.basename(path)}
        for k in ("expectancy_pct", "expectancy_t", "n_sessions", "n_trades", "halves",
                  "topk", "max_day_chg_pct", "created_at",
                  # CG191 (2026-12-03): 표본 구성(in-sample vs OOS) — 게이트가 '어느 표본'의
                  # 순기대인지 요약에 남기기 위해 함께 읽는다(기존 후보 파일엔 없는 키 = 무영향).
                  "train_end", "train_boundary_source", "sample_composition",
                  "expectancy_in_sample_pct", "in_sample_sessions",
                  "expectancy_oos_pct", "oos_sessions", "oos_trades", "oos_t", "oos_halves"):
            if k in data:
                rec[k] = data[k]
        return rec
    except (OSError, ValueError, TypeError):
        return None


def _fill_rejection_evidence(result: Dict, *, cand_auc: float, cand_metric: str,
                             robust_oos, meta: Dict, champion_dir: str,
                             legacy_baseline_cap: float) -> None:
    """거부 분기의 요약에 '무엇을 막았는가'를 채운다(감사·재검증용).

    WHY (2026-10-05 CG122 실측): 종전엔 돈 기준 거부 분기에서 판정 대상 수치가 통째로 비어
    요약 JSON 에 status·reason 만 남았다(auc null · baseline null). 하한 게이트(2026-10-08
    CG135)도 같은 이유로 같은 키를 채운다 — 거부된 후보의 AUC·기준선·robust 값이 사라지면
    '무엇이 얼마나 모자랐는가'를 사후에 재판정할 수 없다.
    """
    base = _champion_baseline(champion_dir, legacy_baseline_cap)
    result.update({
        "candidate_auc": round(cand_auc, 4),
        "candidate_metric": cand_metric,
        "candidate_robust_oos_auc": (robust_oos or {}).get("value"),
        "champion_auc_before": round(_read_champion_auc(champion_dir), 4),
        "champion_baseline": round(float(base["value"]), 4),
        "champion_baseline_source": base["source"],
        "model_aucs": meta.get("model_aucs", {}),
        "n_rows": meta.get("n_rows"),
        "n_features": meta.get("n_features"),
        "up_rate": meta.get("up_rate"),
        "retrained_at": meta.get("retrained_at"),
    })


def _expectancy_verdict(candidate, champion, *, min_pct: float, min_sessions: int,
                        min_trades: int, min_improvement: float):
    """돈 기준(체결 가능 OOS 순기대) 증거로 승격 가부를 판정한다.

    반환: (기록할 요약 dict, 거부 사유 문자열 또는 None).
    WHY: AUC 는 순기대와 상관하지 않는다(실측 n=8: +0.10/−0.24). 승격은 **돈 증거**로만 한다.
    요구 조건(모두 만족해야 승격):
      ① 증거 파일에 expectancy_pct 가 있을 것(누락 = 증거 없음 → 승격 안 함)
      ② expectancy_pct > min_pct (기본 0 = 순기대 양수)
      ③ 세션·표본 수 ≥ 사전등록 최소치(얇은 표본의 운값 배제)
      ④ 앞/뒤 절반 모두 양수(split-sample 안정성)
      ⑤ 챔피언 기준선(같은 프로토콜) 대비 +min_improvement 이상
    """
    summary: Dict = {"present": candidate is not None}
    if candidate is None or candidate.get("expectancy_pct") is None:
        return summary, ("돈 증거 없음(<후보>/robust_oos.json 의 expectancy_pct) — "
                         "scripts/model_metric_protocol_audit.py 로 측정하라")
    # ── 표본 정의 (CG191, 2026-12-03 · 리뷰보드 승인 범위: '측정 정의'만) ────────────────
    # WHY: 종전엔 표본 구분이 없어, 후보의 학습구간과 게이트 표본이 겹치면 **학습한 세션의
    # 성적**이 승격 근거가 됐다(실측 2026-12-02: 후보 fit_end=11-16 · 표본 종료 11-09 →
    # 113/113 세션 in-sample, OOS 0). robust_oos.json 에 OOS 분해가 있으면 **OOS 표본**으로
    # 판정한다. 분해가 없는 옛 후보 파일은 종전 동작 그대로(전체 표본)다 — 키 부재 = 무영향.
    oos_n = candidate.get("oos_sessions")
    # 2026-12-03 리뷰(확신도 높음, 파일:라인 champion_promote L186): 종전 조건은 train_end 까지
    # 요구해서, OOS 필드는 있는데 학습경계가 빠진 파일이 **legacy 경로(전체 표본)로 미끄러져**
    # 0세션 후보가 양수 in-sample 순기대로 통과할 수 있었다. 필드가 하나라도 있으면 분해 파일로
    # 간주하고, 경계가 없으면 '불완전한 증거'로 거부한다(fail-closed).
    has_oos_fields = oos_n is not None
    if has_oos_fields and candidate.get("train_end") is None:
        summary["sample_definition"] = "oos(분해 불완전)"
        summary["source"] = candidate.get("source")
        return summary, ("돈 증거의 OOS 분해가 불완전하다 — train_end(학습경계)가 없어 in-sample/OOS 를 "
                         "가를 수 없다(측정 불가). scripts/_expectancy_is_oos_split.py "
                         "--write-robust-oos 로 다시 측정하라")
    has_oos_split = has_oos_fields
    if has_oos_split:
        summary["sample_definition"] = "oos(학습경계 이후 세션)"
        summary["train_end"] = candidate.get("train_end")
        summary["in_sample_pct"] = candidate.get("expectancy_in_sample_pct")
        summary["in_sample_sessions"] = candidate.get("in_sample_sessions")
        summary["all_pct"] = candidate.get("expectancy_pct")
        summary["all_sessions"] = candidate.get("n_sessions")
        summary["source"] = candidate.get("source")
        if int(oos_n) == 0:
            return summary, (
                "돈 증거의 OOS 표본이 0세션 — 학습경계 train_end=%s 가 게이트 표본 종료보다 "
                "뒤라 전 표본(%s세션)이 in-sample 이다(측정 불가, 음수로 단정하지 않는다). "
                "재학습 시 fit_end 상한(CG191)을 적용해 OOS 세션을 남겨야 승격 판정이 성립한다"
                % (candidate.get("train_end"), candidate.get("n_sessions")))
        if candidate.get("expectancy_oos_pct") is None:
            return summary, ("돈 증거의 OOS 순기대 값이 없다(oos_sessions=%s) — 분해 파일이 불완전하다"
                             % oos_n)
        exp = float(candidate["expectancy_oos_pct"])
        ns = int(oos_n)
        nt = int(candidate.get("oos_trades") or 0)
        halves = candidate.get("oos_halves") or {}
    else:
        summary["sample_definition"] = "all(분해 없음 — 옛 후보 파일)"
        exp = float(candidate["expectancy_pct"])
        ns = int(candidate.get("n_sessions") or 0)
        nt = int(candidate.get("n_trades") or 0)
        halves = candidate.get("halves") or {}
    champ_has_oos = (champion is not None and champion.get("oos_sessions") is not None
                     and champion.get("expectancy_oos_pct") is not None)
    if champ_has_oos:
        champ_exp = champion.get("expectancy_oos_pct")
        champ_def = "oos"
    else:
        champ_exp = None if champion is None else champion.get("expectancy_pct")
        champ_def = "all"
    summary.update({"pct": exp, "sessions": ns, "trades": nt, "halves": halves,
                    "champion_pct": champ_exp, "champion_sample_definition": champ_def,
                    "t": candidate.get("oos_t") if has_oos_split else candidate.get("expectancy_t"),
                    "source": candidate.get("source")})
    # 표본 정의 일치 강제 (2026-12-03 리뷰, 확신도 높음): 후보가 OOS 인데 챔피언이 전체 표본이면
    # 비교가 apples/oranges 다 — legacy 후보의 in-sample 부풀림이 OOS 챔피언을 이기거나(허위 통과),
    # 반대로 신형 후보가 부풀려진 챔피언 숫자를 못 넘어 영구 차단된다. 정의가 다르면 판정하지 않는다.
    if (champ_def == "all") != (not has_oos_split):
        return summary, ("표본 정의 불일치 — 후보 %s vs 챔피언 %s. 같은 프로토콜로 양쪽을 측정해야 "
                         "비교가 성립한다(scripts/_expectancy_is_oos_split.py --write-robust-oos 를 "
                         "양쪽 디렉터리에 실행)" % ("oos" if has_oos_split else "all", champ_def))
    why: list[str] = []
    if exp <= min_pct:
        why.append(f"순기대 {exp:+.3f}%p ≤ 문턱 {min_pct:+.3f}%p")
    if ns < min_sessions:
        why.append(f"세션 {ns} < 최소 {min_sessions}")
    if nt < min_trades:
        why.append(f"표본 {nt} < 최소 {min_trades}")
    if halves.get("stable") != "both_positive":
        why.append(f"분할표본 불안정(앞 {halves.get('front_pct')} / 뒤 {halves.get('back_pct')})")
    if champ_exp is None:
        why.append("챔피언 기준선 순기대 없음 — 같은 프로토콜로 챔피언을 먼저 측정하라")
    elif exp < float(champ_exp) + min_improvement:
        why.append(f"챔피언 {float(champ_exp):+.3f}%p 대비 개선 부족(≥ +{min_improvement}%p 필요)")
    return summary, ("; ".join(why) or None)


def _latest_training_result(candidate_dir: str) -> Optional[str]:
    paths = sorted(glob.glob(os.path.join(candidate_dir, "training-result-*.json")))
    return paths[-1] if paths else None


def _read_json(path: str) -> Dict:
    with open(path) as f:
        return json.load(f)


def _read_champion_auc(champion_dir: str) -> float:
    path = os.path.join(champion_dir, "auc.txt")
    try:
        with open(path) as f:
            return float(f.read().strip())
    except (OSError, ValueError):
        return 0.0


def _champion_baseline(champion_dir: str, legacy_cap: float) -> Dict:
    """비교 기준선 — 다중 시드 기록이 있으면 그것, 없으면 운값을 상한까지만 인정.

    ``metric`` 도 함께 돌려준다: 기준선이 ``auc_mean``(다중 시드)인데 후보가 단일 분할만
    있으면 비교 자체가 성립하지 않으므로(지표 동형성) 호출부가 그것을 검사한다.
    """
    path = os.path.join(champion_dir, "robust_auc.json")
    try:
        data = _read_json(path)
        val = float(data.get("robust_auc"))
        return {"value": val, "source": "robust_auc.json",
                "metric": data.get("metric"),
                "protocol": data.get("protocol"), "recorded_at": data.get("recorded_at")}
    except (OSError, ValueError, TypeError, KeyError):
        pass
    raw = _read_champion_auc(champion_dir)
    return {"value": min(raw, legacy_cap), "source": "auc.txt(legacy, capped)",
            "metric": "ensemble_auc", "raw_auc_txt": raw, "cap": legacy_cap}


def _missing(paths: List[str]) -> List[str]:
    return [os.path.basename(p) for p in paths if not os.path.exists(p)]


def _backup_champion(champion_dir: str) -> Optional[str]:
    """Move the incumbent aside so a bad promote can be reverted by hand."""
    if not os.path.isdir(champion_dir):
        return None
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    prev = os.path.join(os.path.dirname(champion_dir.rstrip("/")), f"champion_prev_{ts}")
    shutil.copytree(champion_dir, prev)
    logger.info("backed up incumbent champion -> %s", prev)

    parent = os.path.dirname(champion_dir.rstrip("/"))
    backups = sorted(glob.glob(os.path.join(parent, "champion_prev_*")))
    for stale in backups[:-KEEP_BACKUPS]:
        shutil.rmtree(stale, ignore_errors=True)
        logger.info("pruned old backup %s", stale)
    return prev


def promote(
    candidate_dir: str,
    champion_dir: str,
    min_auc: float = 0.53,
    min_improvement: float = 0.0,
    dry_run: bool = False,
    legacy_baseline_cap: float = 0.53,
    max_std: Optional[float] = 0.05,
    require_expectancy: bool = False,
    min_expectancy_pct: float = 0.0,
    min_expectancy_sessions: int = 40,
    min_expectancy_trades: int = 30,
    min_expectancy_improvement_pct: float = 0.1,
    require_robust: bool = False,
    min_robust_auc: Optional[float] = None,
    min_expectancy_t: Optional[float] = None,
) -> Dict:
    """Compare a trained candidate against the incumbent and promote if better.

    Returns a summary dict; ``promoted`` tells whether the champion was replaced.
    Never raises for a merely-worse candidate — that is a normal outcome.

    ``min_auc`` / ``legacy_baseline_cap`` = **0.53** (2026-09-25 실측 근거로 하향)
        0.55 는 달성 불가능한 문턱이었다. 5폴드×5시드 실측에서:
          · 챔피언 로버스트 AUC ≈ 0.523, 최고 실험 0.5405, as-of 패치 후 4구성 0.5326~0.5400
          · 즉 실질 상한이 ≈0.54 이므로 0.55 는 **어떤 정직한 후보도 통과 못 하는 잠금**이었고,
            그 결과 챔피언이 2026-08-14 이후 동결되어 train/serve skew 만 커졌다.
        0.53 은 실측 하한(0.5326) 바로 아래로, "동결 해제"와 "잡음 승격 방지"의 균형점이다.
        근거: docs/asof_measurement_20260925.md
    ``legacy_baseline_cap``: 챔피언에 다중 시드 기록이 없을 때 ``auc.txt`` 를 이 값까지만
    인정한다(단일 시드 운값이 승격을 잠그는 것을 막는다).
    ``max_std``: 다중 시드 std 가 이 값을 넘는 후보는 거부(None/0 이하면 비활성).
    """
    result: Dict = {
        "promoted": False,
        "candidate_dir": candidate_dir,
        "champion_dir": champion_dir,
        "min_auc": min_auc,
        "min_improvement": min_improvement,
        "legacy_baseline_cap": legacy_baseline_cap,
        "max_std": max_std,
        "min_robust_auc": min_robust_auc,
        "min_expectancy_t": min_expectancy_t,
    }

    latest_result = _latest_training_result(candidate_dir)
    required = [os.path.join(candidate_dir, n) for n in MODEL_FILES + CONTRACT_FILES]
    missing = _missing(required)
    if latest_result is None or missing:
        result["reason"] = (
            f"candidate incomplete (result_json={'none' if latest_result is None else 'ok'}, "
            f"missing={missing})"
        )
        logger.error("promote skipped: %s", result["reason"])
        result["status"] = "invalid_candidate"
        return result

    meta = _read_json(latest_result)
    # 후보 지표: 다중 시드 평균(auc_mean) 우선, 없으면 단일 시드 ensemble_auc.
    cand_auc = float(meta.get("auc_mean") or meta.get("ensemble_auc") or 0.0)
    cand_metric = "auc_mean" if meta.get("auc_mean") is not None else "ensemble_auc"
    # 다중 폴드 OOS 지표(있으면) — 정책/관측에 쓴다.
    robust_oos = _read_robust_oos(candidate_dir)
    if robust_oos:
        result["candidate_robust_oos"] = robust_oos
    want_robust = (require_robust or os.environ.get("PROMOTE_REQUIRE_ROBUST", "0") == "1")
    if want_robust:
        if robust_oos is None:
            result["status"] = "kept_incumbent"
            result["reason"] = ("다중 폴드 OOS 지표(robust_oos.json)가 없다 — "
                                "단일 분할 AUC 는 OOS 순위와 반대(스피어만 −0.81)라 비교 근거가 못 된다. "
                                "scripts/model_metric_protocol_audit.py 로 먼저 측정하라")
            logger.warning("promote skipped: %s", result["reason"])
            return result
        cand_auc, cand_metric = robust_oos["value"], robust_oos["metric"]

    # ── 돈 기준 증거 게이트 (2026-10-03 신설) ────────────────────────────────────
    # WHY: AUC 는 순기대와 상관하지 않는다(실측 2026-10-02, n=8: 단일분할 +0.10 / 다중폴드 −0.24).
    # 승격의 최종 기준은 **체결 가능 OOS 순기대**다. 증거가 없거나 표본이 얇으면 승격하지 않는다.
    # 증거 파일: <후보>/robust_oos.json (scripts/model_metric_protocol_audit.py 가 쓴다).
    if require_expectancy:
        exp_txt, why = _expectancy_verdict(
            candidate=robust_oos, champion=_read_robust_oos(champion_dir),
            min_pct=min_expectancy_pct, min_sessions=min_expectancy_sessions,
            min_trades=min_expectancy_trades, min_improvement=min_expectancy_improvement_pct)
        result["expectancy_gate"] = exp_txt
        if why:
            result["status"] = "kept_incumbent"
            result["reason"] = "돈 기준 게이트 거부: " + why
            # ⚠ 실측 갭 수리(2026-10-05 CG122): 종전엔 이 분기에서 **판정 대상 수치가 통째로
            # 비었다** — 아래 result.update({...}) 는 게이트 **뒤**에 있어서, 돈 기준으로 거부된
            # 후보의 요약 JSON 은 status·reason 만 있고 auc·champion_baseline 이 전부 null 이었다
            # (실측: cg122_promote.json → auc null · baseline null). 감사·재검증에 필요한
            # '무엇을 막았는가'가 사라지므로 거부 분기에서도 같은 키를 채운다.
            _base = _champion_baseline(champion_dir, legacy_baseline_cap)
            result.update({
                "candidate_auc": round(cand_auc, 4),
                "candidate_metric": cand_metric,
                "candidate_robust_oos_auc": (robust_oos or {}).get("value"),
                "champion_auc_before": round(_read_champion_auc(champion_dir), 4),
                "champion_baseline": round(float(_base["value"]), 4),
                "champion_baseline_source": _base["source"],
                "model_aucs": meta.get("model_aucs", {}),
                "n_rows": meta.get("n_rows"),
                "n_features": meta.get("n_features"),
                "up_rate": meta.get("up_rate"),
                "retrained_at": meta.get("retrained_at"),
            })
            logger.warning("promote skipped: %s", result["reason"])
            return result

    # ── 정직 하한 게이트 (2026-10-08, CG135) — 기본 None = 프로덕션 무변경 ─────────
    # WHY(실측): `config/objective.json` 의 `goal.acceptance` 는 `min_robust_auc: 0.5` ·
    # `min_live_signals: 1` 을 선언하는데 **어떤 .py/.sh 도 읽지 않는다**(grep 0건, 2026-10-07 실측).
    # 사후 실례 = CG133: 후보 `robust_oos.json` 값 **0.4737 < 0.5** 인데 dry-run 이
    # `would_promote` 를 냈다(비교 대상이 in-sample `ensemble_auc` 0.6083 이었고 그 하한
    # `min_auc=0.53` 은 `full_pipeline_dd.sh` 에 하드코딩). 같은 후보의 순기대 t 는 **0.73**
    # (95% CI 0 포함)이었는데 `_expectancy_verdict` 에는 t 요건이 없다 — 닫을 때는 t≥2 를 쓰면서
    # 열 때는 안 쓰는 비대칭이다. 두 하한을 **명시 플래그로만** 강제한다(기본 None = 종전 동작 비트 동일).
    # 정책 선택(A 강제 / B 은퇴)은 게이트 문턱 변경이라 리뷰보드 승인 대상 → 코드는 준비, 플래그는 OFF.
    if min_robust_auc is not None:
        rob = (robust_oos or {}).get("value")
        if rob is None or float(rob) < float(min_robust_auc):
            result["status"] = "kept_incumbent"
            result["reason"] = (
                "다중 폴드 OOS AUC 하한 미달: 후보 "
                + ("없음(robust_oos.json 부재)" if rob is None else f"{float(rob):.4f}")
                + f" < {float(min_robust_auc):.4f} "
                "(objective.json goal.acceptance.min_robust_auc)")
            _fill_rejection_evidence(result, cand_auc=cand_auc, cand_metric=cand_metric,
                                     robust_oos=robust_oos, meta=meta,
                                     champion_dir=champion_dir,
                                     legacy_baseline_cap=legacy_baseline_cap)
            logger.warning("promote skipped: %s", result["reason"])
            return result
    if min_expectancy_t is not None:
        t_val = None if robust_oos is None else robust_oos.get("expectancy_t")
        if t_val is None or float(t_val) < float(min_expectancy_t):
            result["status"] = "kept_incumbent"
            result["reason"] = (
                "순기대 유의성 하한 미달: 후보 t "
                + ("없음(robust_oos.json 에 expectancy_t 없음)" if t_val is None
                   else f"{float(t_val):.2f}")
                + f" < {float(min_expectancy_t):.2f} — 순기대가 0 과 구별되지 않는다"
                "[사후 실례 CG133 t 0.73 · 95% CI 0 포함]")
            _fill_rejection_evidence(result, cand_auc=cand_auc, cand_metric=cand_metric,
                                     robust_oos=robust_oos, meta=meta,
                                     champion_dir=champion_dir,
                                     legacy_baseline_cap=legacy_baseline_cap)
            logger.warning("promote skipped: %s", result["reason"])
            return result

    baseline = _champion_baseline(champion_dir, legacy_baseline_cap)
    champ_auc = float(baseline["value"])
    # 라이브 스코어 게이트 상태는 항상 결과에 남긴다(승격 여부와 무관하게 관측 가능하게).
    live_gate = _read_live_score_gate(candidate_dir)
    result["live_score_gate"] = {"ok": live_gate["ok"], "why": live_gate["why"]}

    # 지표 동형성 가드 (2026-09-25): 기준선이 **다중 시드(auc_mean)** 인데 후보가
    # 단일 분할만 있으면 비교가 성립하지 않는다. 실측 예: champion_cand_fair 의 0.5513 은
    # 단일 분할(ensemble_auc, std 없음)이고 다중 시드 후보는 0.5058/0.5209 로 더 낮다.
    # 기준선 metric 이 ensemble_auc(생산 학습 경로)면 단일 분할끼리 비교이므로 통과시킨다 —
    # 여기서 무조건 막으면 생산 경로가 영원히 승격 못 하는 새 잠금이 생긴다.
    base_metric = baseline.get("metric")
    if (baseline["source"] == "robust_auc.json" and base_metric == "auc_mean"
            and meta.get("auc_mean") is None):
        result["status"] = "kept_incumbent"
        result["reason"] = (
            f"후보에 다중 시드 auc_mean 이 없다(단일 분할 ensemble_auc="
            f"{meta.get('ensemble_auc')}) — 기준선이 다중 시드({champ_auc:.4f}, "
            f"{base_metric})라 비교 불가. 다중 시드로 다시 학습하라"
        )
        logger.warning("promote skipped: %s", result["reason"])
        return result
    result.update({
        "candidate_auc": round(cand_auc, 4),
        "candidate_metric": cand_metric,
        "candidate_auc_std": meta.get("auc_std"),
        "champion_auc_before": round(_read_champion_auc(champion_dir), 4),
        "champion_baseline": round(champ_auc, 4),
        "champion_baseline_source": baseline["source"],
        "model_aucs": meta.get("model_aucs", {}),
        "n_rows": meta.get("n_rows"),
        "n_features": meta.get("n_features"),
        "up_rate": meta.get("up_rate"),
        "retrained_at": meta.get("retrained_at"),
    })

    # auc.txt in the candidate must agree with the metadata we are about to trust.
    cand_auc_file = _read_champion_auc(candidate_dir)
    if abs(cand_auc_file - float(meta.get("ensemble_auc") or 0.0)) > 0.02:
        result["status"] = "invalid_candidate"
        result["reason"] = (
            f"candidate auc.txt ({cand_auc_file:.4f}) disagrees with "
            f"training-result ensemble_auc ({float(meta.get('ensemble_auc') or 0.0):.4f})"
        )
        logger.error("promote skipped: %s", result["reason"])
        return result

    if cand_auc < min_auc:
        result["status"] = "kept_incumbent"
        result["reason"] = f"candidate {cand_metric} {cand_auc:.4f} < floor {min_auc:.2f}"
        logger.warning("promote skipped: %s", result["reason"])
        return result

    # 안정성: 다중 시드 std 가 있으면 과변동 후보는 거부한다(운으로 오른 후보 방지).
    cand_std = meta.get("auc_std")
    if max_std is not None and cand_std is not None and float(cand_std) > max_std:
        result["status"] = "kept_incumbent"
        result["reason"] = (f"candidate auc_std {float(cand_std):.4f} > max_std "
                            f"{max_std:.4f} (시드 간 변동이 큼)")
        logger.warning("promote skipped: %s", result["reason"])
        return result

    if cand_auc < champ_auc + min_improvement - 1e-9:
        result["status"] = "kept_incumbent"
        result["reason"] = (
            f"candidate {cand_metric} {cand_auc:.4f} did not beat champion baseline "
            f"{champ_auc:.4f} ({baseline['source']}) (+{min_improvement:.4f} required)"
        )
        logger.warning("promote skipped: %s", result["reason"])
        return result

    if dry_run:
        if not live_gate["ok"]:
            result["status"] = "would_block_live_score"
            result["reason"] = ("dry-run: 수치 게이트는 통과하나 라이브 스코어 게이트가 실제 승격을 "
                                "막는다 — " + live_gate["why"])
            logger.warning("dry-run: would be blocked by live score gate: %s", live_gate["why"])
            return result
        result["status"] = "would_promote"
        result["reason"] = "dry-run: incumbent left untouched"
        logger.info("dry-run: would promote %.4f over baseline %.4f (%s)",
                    cand_auc, champ_auc, baseline["source"])
        return result

    if not live_gate["ok"]:
        result["status"] = "blocked_live_score"
        result["reason"] = "라이브 스코어 게이트 미통과 — 승격 거부: " + live_gate["why"]
        logger.error("promote blocked: %s", result["reason"])
        return result

    # ── no-op 승격 차단 (2026-12-05 실측) ────────────────────────────────────────
    #  롤백 감시가 같은 아티팩트를 '직전 챔피언'으로 골라 되돌리면 백업·기준선 메타·교체로그만
    #  새로 쓰이고 모델은 그대로다(실측: prev 해시 == champion 해시). 기준선 robust_auc.json 의
    #  protocol 이 'val split' 로 덮여 다음 후보 비교가 다른 자로 재게 되므로 여기서 멈춘다.
    cand_sig, champ_sig = _artifact_sig(candidate_dir), _artifact_sig(champion_dir)
    if cand_sig is not None and cand_sig == champ_sig:
        result["status"] = "noop_identical"
        result["reason"] = ("candidate artifact is byte-identical to incumbent — 승격 아님"
                            "(백업·기준선 메타·교체로그를 건드리지 않는다)")
        logger.warning("promote skipped: %s", result["reason"])
        return result

    backup = _backup_champion(champion_dir)
    os.makedirs(champion_dir, exist_ok=True)
    for name in MODEL_FILES + CONTRACT_FILES:
        shutil.copy2(os.path.join(candidate_dir, name), os.path.join(champion_dir, name))
    shutil.copy2(latest_result, os.path.join(champion_dir, os.path.basename(latest_result)))
    # 다음 비교를 동일 기준으로 하도록 승격 지표를 기록한다.
    with open(os.path.join(champion_dir, "robust_auc.json"), "w") as f:
        json.dump({
            "robust_auc": round(cand_auc, 6),
            "metric": cand_metric,
            "auc_std": cand_std,
            "protocol": f"{cand_metric} on candidate val split (n_rows={meta.get('n_rows')})",
            "model_aucs": meta.get("model_aucs", {}),
            "recorded_at": datetime.now().isoformat(timespec="seconds"),
            "replaced_baseline": round(champ_auc, 6),
            "replaced_source": baseline["source"],
        }, f, ensure_ascii=False, indent=2)

    result.update({
        "promoted": True,
        "status": "promoted",
        "auc": round(cand_auc, 4),
        "champion_auc_after": round(cand_auc, 6),
        "backup_dir": backup,
        "reason": (f"candidate {cand_metric} {cand_auc:.4f} >= baseline {champ_auc:.4f} "
                   f"({baseline['source']}) and >= floor {min_auc:.2f}"),
    })
    logger.info("PROMOTED candidate (%s=%.4f) over baseline (%.4f, %s)",
                cand_metric, cand_auc, champ_auc, baseline["source"])
    return result


def main() -> int:
    ap = argparse.ArgumentParser(description="Guarded champion promotion")
    ap.add_argument("--candidate", default="app/models/champion_cand")
    ap.add_argument("--champion", default="app/models/champion")
    ap.add_argument("--min-auc", type=float, default=0.53,
                    help="거부선: 이 값 미만 후보는 절대 승격하지 않는다 "
                         "(2026-09-25 실측 상한 ≈0.54 에 맞춰 0.55→0.53 하향)")
    ap.add_argument("--min-improvement", type=float, default=0.0,
                    help="현 챔피언 대비 최소 개선폭 (0.0 = 동률까지 허용)")
    ap.add_argument("--legacy-baseline-cap", type=float, default=0.53,
                    help="챔피언에 다중 시드 기록이 없을 때 auc.txt 를 인정하는 상한 "
                         "(단일 시드 운값이 승격을 잠그지 못하게 한다)")
    ap.add_argument("--max-std", type=float, default=0.05,
                    help="후보 auc_std 상한(초과 시 거부). 0 이하면 비활성")
    ap.add_argument("--summary-out", default="app/reports/ml_result.json")
    ap.add_argument("--dry-run", action="store_true")
    # ── 돈 기준 증거 게이트 (2026-10-03) — objective.json 의 게이트가 값을 넘긴다 ──
    ap.add_argument("--require-expectancy", action="store_true",
                    help="체결 가능 OOS 순기대 증거가 없거나 기준 미달이면 승격 거부")
    ap.add_argument("--min-expectancy-pct", type=float, default=0.0,
                    help="후보 순기대 하한(%%p). 기본 0 = 양수 요구")
    ap.add_argument("--min-expectancy-sessions", type=int, default=40,
                    help="최소 세션 수(얇은 표본의 운값 배제)")
    ap.add_argument("--min-expectancy-trades", type=int, default=30,
                    help="최소 표본(후보 행) 수")
    ap.add_argument("--min-expectancy-improvement-pct", type=float, default=0.1,
                    help="챔피언 기준선(같은 프로토콜) 대비 최소 개선폭(%%p)")
    ap.add_argument("--require-robust", action="store_true",
                    help="다중 폴드 OOS 지표(robust_oos.json) 없이는 승격하지 않는다")
    # ── 정직 하한 게이트 (2026-10-08, CG135) — 기본 None = 종전 동작 비트 동일 ──
    ap.add_argument("--min-robust-auc", type=float, default=None,
                    help="후보 robust_oos.json 의 robust_auc 하한. 미지정 = 미강제(종전 동작). "
                         "objective.json goal.acceptance.min_robust_auc(0.5)를 강제할 때 쓴다")
    ap.add_argument("--min-expectancy-t", type=float, default=None,
                    help="후보 순기대 t 통계량 하한. 미지정 = 미강제(종전 동작). "
                         "t<2 = 순기대가 0 과 구별되지 않음")
    args = ap.parse_args()

    logging.basicConfig(level=logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")

    result = promote(
        candidate_dir=args.candidate,
        champion_dir=args.champion,
        min_auc=args.min_auc,
        min_improvement=args.min_improvement,
        dry_run=args.dry_run,
        legacy_baseline_cap=args.legacy_baseline_cap,
        max_std=args.max_std if args.max_std > 0 else None,
        require_expectancy=args.require_expectancy,
        min_expectancy_pct=args.min_expectancy_pct,
        min_expectancy_sessions=args.min_expectancy_sessions,
        min_expectancy_trades=args.min_expectancy_trades,
        min_expectancy_improvement_pct=args.min_expectancy_improvement_pct,
        require_robust=args.require_robust,
        min_robust_auc=args.min_robust_auc,
        min_expectancy_t=args.min_expectancy_t,
    )

    if args.summary_out:
        os.makedirs(os.path.dirname(args.summary_out) or ".", exist_ok=True)
        payload = {
            "auc": result.get("candidate_auc"),
            "candidate_metric": result.get("candidate_metric"),
            "promoted": result["promoted"],
            "status": result.get("status"),
            "reason": result.get("reason"),
            "champion_auc_before": result.get("champion_auc_before"),
            "champion_baseline": result.get("champion_baseline"),
            "champion_baseline_source": result.get("champion_baseline_source"),
            "champion_auc_after": result.get("champion_auc_after"),
            "model_aucs": result.get("model_aucs", {}),
            "n_rows": result.get("n_rows"),
            "n_features": result.get("n_features"),
            "up_rate": result.get("up_rate"),
            "retrained_at": result.get("retrained_at"),
            # ⚠ 실측 갭 수리(2026-10-05 CG122): 승격을 실제로 막은 **돈 기준 게이트의 구조화
            # 증거**(순기대 %p·세션·거래·앞/뒤 절반·챔피언 대비)와 라이브 스코어 게이트가
            # payload 에서 빠져 있어, 구동기 파서가 원장에 실을 수 없었다(원장엔 prose 사유만).
            "expectancy_gate": result.get("expectancy_gate"),
            "live_score_gate": result.get("live_score_gate"),
            "candidate_robust_oos": result.get("candidate_robust_oos"),
            "acceptance_floors": {"min_robust_auc": result.get("min_robust_auc"),
                                  "min_expectancy_t": result.get("min_expectancy_t")},
            "decided_at": datetime.now().isoformat(timespec="seconds"),
        }
        with open(args.summary_out, "w") as f:
            json.dump(payload, f, ensure_ascii=False, indent=2)

    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 5 if result.get("status") == "invalid_candidate" else 0


if __name__ == "__main__":
    raise SystemExit(main())
