#!/usr/bin/env python3
"""wf_wave — 장기 패널 빌드 + walk-forward(확장창) 교차검증.

배경: 지금까지의 AUC 는 고정 분할(60/20/20)에 따라 ±0.03 흔들렸다
(같은 설정이 0.6015 / 0.5704 / 0.5463). 또 패널이 49종목×180일 = 5,885행뿐이라
8일 호라이즌 라벨의 겹침을 감안하면 유효 표본이 더 작다.

이 스크립트는 두 가지를 한 번에 한다.
  1) 장기 패널 빌드(--days 420, 기본 캐시 /app/app/models/wf/panel_420.npz)
  2) 확장창 walk-forward: 날짜를 (folds+1)개 블록으로 나눠
     fold i → 학습 = 블록 0..i, 테스트 = 블록 i+1 (경계 h거래일 purge)
     각 fold 에서 피처 선택은 **그 fold 의 학습 구간에서만** 계산한다.

판정 기준은 fold 평균 AUC(그리고 fold 간 표준편차)다. 단일 분할 값은 쓰지 않는다.

실행(컨테이너):
  cd /app && OMP_NUM_THREADS=4 python -u scripts/wf_wave.py            # 본 실행(2~3시간)
  cd /app && OMP_NUM_THREADS=4 python -u scripts/wf_wave.py --smoke    # 경로 검증
결과: /app/reports/overnight/wf_wave.jsonl + wf_wave_summary.json
"""

import argparse
import json
import logging
import os
import sys
import traceback
from datetime import datetime, timedelta

import numpy as np
import pandas as pd

sys.path.insert(0, "/app")
sys.path.insert(0, "/app/scripts")

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

import extra_experiments as ex  # noqa: E402
import train_curated as tc  # noqa: E402
import panel_meta  # noqa: E402  (RB2/F3: 완성 패널 재사용 시 '빌드 조건' 검증)

ml = ex._load_driver()
_ORIG_SELECT = tc.select_curated_features

BASE = {"horizon": 8, "q": 0.3, "select": "top30",
        "recipe": {"lr": 0.03, "depth": 4, "n_estimators": 1500}}

CONFIGS = [
    {"id": "WF1", **BASE, "desc": "승자: h8 + 분위0.3 + top30"},
    {"id": "WF2", **BASE, "select": "top40", "desc": "h8 + 분위0.3 + top40"},
    {"id": "WF3", **BASE, "horizon": 5, "desc": "h5 + 분위0.3 + top30"},
    {"id": "WF4", **BASE, "horizon": 6, "select": "top40", "desc": "h6 + top40 (분할 편차 최소)"},
    {"id": "WF5", **BASE, "recipe": {"lr": 0.02, "depth": 3, "n_estimators": 2000},
     "desc": "h8 + lr0.02 d3 est2000"},
]


def edge_of(col, y):
    m = ~np.isnan(col)
    x, yy = col[m], y[m]
    if len(x) < 50 or len(np.unique(x)) < 2 or yy.min() == yy.max():
        return 0.0
    order = np.argsort(x, kind="mergesort")
    ranks = np.empty(len(x), dtype=float)
    ranks[order] = np.arange(1, len(x) + 1, dtype=float)
    xs = x[order]
    i = 0
    while i < len(xs):
        j = i
        while j + 1 < len(xs) and xs[j + 1] == xs[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = (i + 1 + j + 1) / 2.0
        i = j + 1
    n1, n0 = int(yy.sum()), len(yy) - int(yy.sum())
    if n1 == 0 or n0 == 0:
        return 0.0
    return abs((ranks[yy == 1].sum() - n1 * (n1 + 1) / 2.0) / (n1 * n0) - 0.5)


def _rankdata(a):
    """평균 순위(동점 = 중간 순위). spearman 을 scipy 없이 계산하기 위한 헬퍼."""
    a = np.asarray(a, dtype=float)
    order = np.argsort(a, kind="mergesort")
    ranks = np.empty(len(a), dtype=float)
    ranks[order] = np.arange(1, len(a) + 1, dtype=float)
    xs = a[order]
    i = 0
    while i < len(xs):
        j = i
        while j + 1 < len(xs) and xs[j + 1] == xs[i]:
            j += 1
        if j > i:
            ranks[order[i:j + 1]] = (i + 1 + j + 1) / 2.0
        i = j + 1
    return ranks


def _spearman(x, y):
    rx = _rankdata(x)
    ry = _rankdata(y)
    rx = rx - rx.mean()
    ry = ry - ry.mean()
    d = float(np.sqrt((rx ** 2).sum() * (ry ** 2).sum()))
    return 0.0 if d == 0 else float((rx * ry).sum() / d)


def ic_scores(X, y, dates, min_dates=10, min_rows=8):
    """**날짜별 횡단면 순위 IC** 기반 피처 점수 (선별 *규칙* 축).

    왜 edge_of 로는 부족한가: edge_of 는 폴드 학습구간을 **풀링**한 순위 AUC 다 →
    ① 날짜 레벨 성분(그 날 전체가 좋았는가)이 지배할 수 있고 ② 소수 날짜/레짐이
    edge 를 만들 수 있다. 모델은 **날짜별 횡단면 순위**로 채점되므로(그 날 안에서만
    종목을 비교) 선별 목적함수를 채점 목적함수에 맞추는 것이 이 축의 가설이다.
    점수 = |평균 IC| × 일관성(다수 방향 날짜 비율) — 부호가 날마다 뒤집히는 피처를
    평균만으로 뽑지 않기 위한 항.
    ⚠ 학습행·학습라벨만 받는다(평가행 미사용 = 누수 없음). 관측날짜 < min_dates → 0.
    반환: (scores ndarray, 관측날짜수 ndarray)
    """
    X = np.asarray(X, dtype=float)
    y = np.asarray(y).astype(int)
    d = np.asarray(dates).astype(str)
    _, di = np.unique(d, return_inverse=True)
    di = np.asarray(di).reshape(-1)
    groups = [np.where(di == g)[0] for g in range(int(di.max()) + 1)]
    ncols = X.shape[1]
    scores = np.zeros(ncols, dtype=float)
    nds = np.zeros(ncols, dtype=int)
    for c in range(ncols):
        col = X[:, c]
        ics = []
        for rows in groups:
            x, yy = col[rows], y[rows]
            m = ~np.isnan(x)
            if int(m.sum()) < min_rows:
                continue
            x, yy = x[m], yy[m]
            if len(np.unique(x)) < 2 or yy.min() == yy.max():
                continue
            ics.append(_spearman(x, yy))
        if len(ics) < min_dates:
            continue
        arr = np.asarray(ics, dtype=float)
        mean = float(arr.mean())
        cons = max(float((arr > 0).mean()), float((arr < 0).mean()))
        scores[c] = abs(mean) * cons
        nds[c] = len(arr)
    return scores, nds


def subset(names, select, X_train, y_train, dates=None):
    if select == "all":
        return list(range(len(names))), "all"
    if select.startswith("curated"):
        keep = set(_ORIG_SELECT(names, select.endswith("48")))
        return [i for i, n in enumerate(names) if n in keep], select
    if select.startswith("ic"):
        # ⚠ dates 없이 돌리면 **다른 규칙(풀링 edge)으로 조용히 바뀐다** → 즉시 실패시킨다.
        if dates is None:
            raise RuntimeError(
                "select=%s 는 학습행 날짜(dates=)를 요구한다 — 날짜별 횡단면 IC 선별이라 "
                "날짜 없이 호출하면 선별 규칙이 달라진다(조용한 폴백 금지)." % select)
        k = int(select.replace("ic", ""))
        sc, _nds = ic_scores(X_train, y_train, dates)
        idx = sorted(int(i) for i in np.argsort(-sc)[:k])
        # 투명성: 풀링 edge top-k 와 몇 개가 겹치는지 남긴다. 선별 규칙이 **실제로 다른
        # 집합**을 고르는지 확인하지 않으면 'Δ0' 을 '효과 없음'으로 오독하게 된다(EV1 사고).
        edges = np.array([edge_of(X_train[:, i].astype(float), y_train)
                          for i in range(len(names))])
        e_top = {int(i) for i in np.argsort(-edges)[:k]}
        return idx, f"ic{k} (edge top{k} 와 {len(e_top & set(idx))}/{k} 겹침)"
    if select.startswith("cnd"):
        # ── 조건부 edge 선별 (2026-10-03 CG76) ─────────────────────────────────
        # 왜: `edge_of` 는 폴드 학습구간을 **풀링**한 순위 AUC 라, 희소 피처는 전 행의 대부분이
        # 0 이어서 |AUC−0.5| 가 0 에 가까워 top-k 에 절대 들어가지 못한다. 실측 근거:
        #   · EV1(2026-09-26) 이벤트 17종 진입 0개 → EV_all == EV_none 비트 동일
        #   · CG67(2026-10-02) disclosure_count_5d 를 42.2% 커버리지로 부활해도 선별 진입 0 →
        #     AUC 불변(0.5350/0.5512 — CG64/CG66 과 소수점 동일)
        # 즉 '피처가 죽어서'가 아니라 **선별 규칙이 희소 피처를 후보에서 탈락시켜서** 모델에 안 들어간다.
        # 이 분기는 비영 행에서만 edge 를 계산해 희소 피처가 dense 피처와 경쟁하게 한다.
        # 비영 표본이 min_nz 미만이면 후보 제외(추정 불가·노이즈 방지). 비영=전 행(dense)이면
        # 풀링 edge 와 값이 같으므로 **축은 희소 피처에만 작용**한다(다른 축과 교락 없음).
        # 반환 desc 에 풀링 edge top-k 와의 겹침을 남겨 '규칙이 실제로 다른 집합을 골랐는지'를
        # 확인 가능하게 한다 — 0 이면 같은 실험을 두 번 돌린 것(EV1 사고)이다.
        k = int(select.replace("cnd", ""))
        Xf = X_train.astype(float)
        yy = np.asarray(y_train).astype(int)
        n_rows = Xf.shape[0]
        min_nz = max(50, int(round(0.005 * n_rows)))   # edge_of 는 len>=50 을 요구한다
        ncols = Xf.shape[1]
        sc = np.zeros(ncols, dtype=float)
        for i in range(ncols):
            col = Xf[:, i]
            nz = ~np.isnan(col) & (col != 0)
            if int(nz.sum()) < min_nz:
                continue                                # 너무 희소 → 후보 제외
            sc[i] = edge_of(col[nz], yy[nz])            # 비영 행에서만 edge
        idx = sorted(int(i) for i in np.argsort(-sc)[:k])
        pool = np.array([edge_of(Xf[:, i], yy) for i in range(ncols)])
        e_top = {int(i) for i in np.argsort(-pool)[:k]}
        return idx, f"cnd{k} (min_nz={min_nz}, edge top{k} 와 {len(e_top & set(idx))}/{k} 겹침)"
    edges = np.array([edge_of(X_train[:, i].astype(float), y_train)
                      for i in range(len(names))])
    k = int(select.replace("top", ""))
    order = np.argsort(-edges)[:k]
    return sorted(int(i) for i in order), f"top{k}"


def dedupe_names(names):
    """패널 피처명의 **중복 라벨을 제거**한다(두 번째부터 `__dupN` 접미사).

    ⚠ 왜 필수인가 (실측 2026-09-25, panel_420_asofpatch.npz):
      피처명 210개 중 14개가 중복(cross_trend, price_volume, target_ma_5, volume_price_trend…)이라
      `df[names]` 가 열을 **238개로 부풀리고 순서를 바꾼다**. 그래서
      `Xtr = transform_matrix(tr[base_names])` 의 열과 `base_names`(이름 목록)가 어긋나고,
      선별 인덱스 `Xtr[:, idx]` 가 **다른 열**을 학습에 넣는다 →
      '기록된 피처 이름'과 '실제 학습 열'이 달라져 **피처 단위 판정이 전부 무효**가 된다.
      증상은 조용하다(예외 없음, AUC 도 정상값). 그래서 이름을 1:1 로 만들어 뿌리에서 막는다.
    """
    seen, out = {}, []
    for n in names:
        if n in seen:
            seen[n] += 1
            out.append(f"{n}__dup{seen[n]}")
        else:
            seen[n] = 0
            out.append(n)
    return out


def _read_codes_file(path):
    """--codes-file 파서: 한 줄에 6자리 코드(쉼표 뒤 주석 허용). 순서 보존·중복 제거."""
    out = []
    seen = set()
    with open(path, encoding="utf-8") as f:
        for line in f:
            c = line.strip().split(",")[0].strip()
            if c.isdigit() and len(c) == 6 and c not in seen:
                seen.add(c)
                out.append(c)
    return out


def _codes_file_sig(path):
    """패널 재사용/체크포인트 비교용 코드집합 서명(내용 해시 + 개수)."""
    if not path:
        return None
    import hashlib
    try:
        with open(path, "rb") as f:
            raw = f.read()
        return {"sha1": hashlib.sha1(raw).hexdigest()[:12],
                "n": len(_read_codes_file(path))}
    except OSError:
        return {"sha1": None, "n": None}


def _filter_codes_present(pg, codes, since, min_days=20):
    """DB 에 실제로 (since 이후) min_days 이상 있는 코드만 남긴다 — 없는 코드를 조용히
    빌드에 넣으면 패널 행 수가 말없이 줄어 '유니버스가 다른 패널'이 된다."""
    if not codes:
        return []
    cur = pg.cursor()
    try:
        cur.execute(
            "SELECT stock_code FROM market_data WHERE stock_code = ANY(%s) "
            "AND trade_date >= %s GROUP BY stock_code HAVING COUNT(*) >= %s",
            (codes, since, min_days))
        ok = {r[0] for r in cur.fetchall()}
    finally:
        cur.close()
    return [c for c in codes if c in ok]


def select_panel_codes(pg, limit, universe="curated", universe_seed=0, log=print,
                       codes_file=None, days=None, end_date=None, **universe_opts):
    """패널 유니버스 코드 선택 — 실험(curated) vs **프로덕션(prod)** 경로 정렬용.

    왜(2026-09-28, CG10/CG9): 지금까지 모든 스윕은 `train_curated._select_universe`
    (KOSDAQ·코드순·최소 50일)로 49~150종목을 골랐는데, **프로덕션 챔피언은
    `app.training.universe.select_training_universe(limit=200, min_days=30, seed=0)`
    = ETF/ETN 제외 + 최근 데이터 순 + seed 셔플** 로 200종목을 고른다. 유니버스가 다르면
    스윕에서 잰 Δ 가 승격 조건을 대표하지 못한다(CG5: 같은 config 가 49종목 +0.0227 →
    150종목 −0.0109 로 부호 반전).

    universe:
      "curated"(기본·현행) — tc._select_universe(limit, market/since/min_days/min_value/order)
      "prod"               — 프로덕션 학습기와 **같은 함수**로 선택(옵션은 무시되고 로그로 알린다).
                             ⚠ prod 는 KOSPI+KOSDAQ 혼합이므로 패널 파일명을 반드시 새로 써라
                             (예: panel_prod200.npz) — 기존 패널을 덮으면 대조군이 사라진다.
      codes_file           — 고정 코드 목록(한 줄 1코드). 수집기와 같은 코드집합으로 패널을
                             만들어 '수집 커버리지 게이트'를 구조적으로 통과시키는 실험용 경로
                             (2026-12-03 CG644). 프로덕션 유니버스 규칙은 건드리지 않는다.
    """
    if codes_file:
        import datetime as _dt
        codes = _read_codes_file(codes_file)
        if not codes:
            raise RuntimeError(f"--codes-file 에 유효 코드가 없다: {codes_file}")
        _end = (_dt.datetime.strptime(end_date, "%Y-%m-%d") if end_date
                else _dt.datetime.now())
        _since = (_end - _dt.timedelta(days=int(days or 420))).strftime("%Y-%m-%d")
        # 짧은 창(45일 idwin 등)에서 20거래일 요구는 전 종목을 떨어뜨린다(실측: 25→0).
        _min_days = max(3, min(20, int(0.5 * int(days or 420))))
        present = _filter_codes_present(pg, codes, _since, min_days=_min_days)
        dropped = [c for c in codes if c not in set(present)]
        log(f"universe[codes_file]: {len(codes)} → {len(present)} 종목 "
            f"(since={_since}, min_days={_min_days} 미만/미존재 제외 {len(dropped)}"
            + (f": {','.join(dropped[:10])}" if dropped else "") + ")")
        if len(present) < 20:
            raise RuntimeError(
                f"--codes-file 유효 종목 {len(present)} < 20 — 유니버스가 너무 좁다({codes_file})")
        return present
    if universe in (None, "curated"):
        return tc._select_universe(pg, limit, **universe_opts)
    if universe != "prod":
        raise ValueError(f"unknown universe={universe!r} (curated|prod)")

    from app.training.universe import select_training_universe
    if universe_opts:
        log(f"⚠ --universe prod: curated 옵션 {sorted(universe_opts)} 는 무시된다 "
            f"(프로덕션 규칙 = ETF/ETN 제외·최근데이터순·min_days=30·seed={universe_seed})")
    codes = select_training_universe(pg, limit=limit, min_days=30, seed=universe_seed)
    return codes


def build_panel(cache, limit, days, log=print, end_date=None, universe="curated",
                universe_seed=0, codes_file=None, **universe_opts):
    """패널을 만들거나 재사용한다 — **패널 경로 단위 advisory 락**으로 감싼 공개 진입점.

    백로그 RB2b ①: 같은 `--panel` 경로에 두 프로세스가 동시에 들어가면 ①같은 체크포인트 교차
    저장(실측 CG92 pair/s 5.05→1.16) ②반쯤 쓰인 패널 read ③같은 산출물 동시 쓰기가 가능했다
    (구동기 락은 '사이클' 단위라 특정 패널 경로를 강제하지 않는다).
      · 기존 npz 가 있으면 **shared(SH)** — 정상 재사용끼리는 서로 막지 않는다.
      · 없으면 **exclusive(EX)** — 빌드 중에는 같은 경로의 다른 사용을 즉시 거부한다.
    못 잡으면 `panel_meta.PanelLockBusy` 로 **명시 실패**한다(조용히 겹쳐 돌지 않는다).

    동작 상세(구간 고정·유니버스 옵션·체크포인트 재개 등)는 `_build_panel_locked` 참조.
    """
    mode = "sh" if os.path.exists(cache) else "ex"
    with panel_meta.PanelLock(cache, mode=mode, log=log):
        return _build_panel_locked(cache, limit, days, log=log, end_date=end_date,
                                   universe=universe, universe_seed=universe_seed,
                                   codes_file=codes_file, **universe_opts)


def _build_panel_locked(cache, limit, days, log=print, end_date=None, universe="curated",
                        universe_seed=0, codes_file=None, **universe_opts):
    """패널 캐시를 만들거나 재사용한다(호출자가 락을 이미 잡았다고 가정).

    end_date: 빌드 구간의 끝 날짜(YYYY-MM-DD). 기본 None = 실행 시각(now).
      ⚠ 왜 필요한가(실측 2026-09-28): 구간이 `end=now` 로 매일 하루씩 밀리므로 **체크포인트가
      날마다 무효화**된다(feature_pipeline 비교 키 = stock_codes·start_date·end_date·code_sig).
      995일 창(32,576 페어·실측 0.368 pair/s = 24.6시간)을 여러 밤에 걸쳐 완주하려면 구간을
      고정해야 한다 — 안 그러면 매일 0% 에서 다시 시작해 영원히 완주하지 못한다(47%에서 두 번 소실).
      고정하면 재개가 실제로 이어지고, 구간이 같으므로 실험 프로토콜도 그대로다.

    universe: "curated"(기본·현행) | "prod"(프로덕션 select_training_universe 와 동일 규칙).
    나머지 universe_opts: `tc._select_universe` 로 전달되는 확장 옵션
      (market/since/min_days/min_value/order). 비우면 현행 기본값(KOSDAQ·코드순·최소 50일).
    ⚠ 캐시는 **파일명으로만** 구분된다 → 유니버스를 바꾸면 반드시 새 파일명을 써라
      (예: --panel /app/app/models/wf/panel_500.npz). 기존 패널을 덮으면 대조군이 사라진다.
    """
    if os.path.exists(cache):
        z = np.load(cache, allow_pickle=True)
        names = dedupe_names([str(n) for n in z["feature_names"]])
        Xc = z["X"]
        if Xc.shape[1] != len(names):
            raise RuntimeError(
                f"패널 파일 불일치: X 열 {Xc.shape[1]}개 vs 피처명 {len(names)}개 ({cache}) "
                f"— 이름↔열 매핑이 깨진 파일이다(중복 라벨로 저장된 흔적). 재빌드하라.")
        df = pd.DataFrame(Xc, columns=names)
        df["date"] = [str(d) for d in z["dates"]]
        df["stock_code"] = [str(c) for c in z["codes"]]
        df["price"] = z["price"].astype(float)
        # CG430(2026-11-22): 익일 시가 진입 라벨용 open 열 — 패널에 있을 때만 붙인다
        # (없는 패널은 기존과 완전히 동일한 df → 회귀 없음).
        if "open" in z.files:
            df["open"] = z["open"].astype(float)
        # ── as-of 앵커 슬라이스 (2026-11-12 CG199 실사고) ──────────────────────────
        # `--end-date` 는 **빌드** 구간만 고정했고, 완성 패널을 재사용할 때는 요청 구간을
        # 무시했다(경고 한 줄뿐). 그래서 '앵커를 2거래일 앞으로 옮긴 재현성 검정'(CG199)이
        # 실제로는 같은 패널(끝 2026-11-09)로 돌아 CG195 와 **비트동일**한 값
        # (ctl 0.5106 · arm 0.5162)을 냈고, 구동기는 이를 '노이즈(=측정됨)'로 기록했다 —
        # 조용한 스냅샷 불일치의 가장 위험한 형태(가짜 재현). 이제 요청 end_date 가 패널 끝보다
        # **앞**이면 그 날짜까지만 잘라 쓴다(=앵커 이동, 폴드 경계도 함께 이동). 패널 끝보다
        # **뒤**면 그 구간을 채울 수 없으므로 명시 실패한다(옛 데이터로 '연장'을 흉내내지 않는다).
        _slice_note = None
        _pmax = str(df["date"].max()) if len(df) else None
        if end_date and _pmax and end_date != _pmax:
            if end_date < _pmax:
                _before = len(df)
                df = df[df["date"].astype(str) <= end_date].reset_index(drop=True)
                if df.empty:
                    raise RuntimeError(
                        f"as-of 슬라이스 결과가 비었다(end_date={end_date}, panel_max={_pmax}, {cache})")
                _slice_note = (_pmax, end_date, _before, len(df))
                log(f"panel as-of 슬라이스: {_pmax} → {end_date} "
                    f"rows {_before} → {len(df)} (앵커 이동 — 패널 파일은 그대로, 실행 뷰만 자름)")
            else:
                raise RuntimeError(
                    f"요청 end_date={end_date} 가 패널 마지막 날짜 {_pmax} 보다 뒤다 — "
                    f"이 패널로는 그 구간을 채울 수 없다(재빌드 필요, {cache})")
        # RB2/F3 — '완성된 npz 재사용' 경로에도 코드/조건 검증을 건다. 종전에는 파일명만 보고
        # 재사용해 ① 피처 코드 변경 후 옛 패널 ② 유니버스·구간 변경 요청에 옛 파일 이 조용히
        # 통과했다(값은 그럴듯하게 나온다 = 조용한 스냅샷 불일치). 기본은 **경고**이고
        # PANEL_META_STRICT=1 일 때만 불일치를 예외로 올린다(사이드카 없는 레거시 패널은 막지 않음).
        _req = {"universe": universe, "universe_seed": universe_seed,
                # `limit` 은 **유니버스 선택 규칙**일 뿐이고, codes_file 이 있으면
                # select_panel_codes 는 그 파일을 그대로 쓴다(limit 로 자르지 않는다).
                # 실측(2026-12-05 03:0x, CG669): 빌드는 `--limit 250`(cg669_build_panel)으로
                # 만들고 스윕은 `--codes-file 250종목` + `--limit` 미지정(기본 50)으로 읽어
                # `limit: meta=250 request=50` 하드 불일치 → 구동기가 완주한 5폴드 짝 비교를
                # '측정무효'로 폐기했다(숫자는 정상이었다: 250종목·314일 격자 동일).
                # codes_file 이 있으면 limit 은 의미가 없으므로 비교에서 뺀다(요청 None = 비교 생략).
                "limit": (None if codes_file else limit),
                "days": days,
                "codes_file": (os.path.basename(codes_file) if codes_file else None),
                "codes_sig": _codes_file_sig(codes_file),
                # 슬라이스한 경우 파일 스냅샷의 끝(_pmax)으로 비교한다 — 우리가 의도적으로
                # 잘라 쓴 것이므로 'end_date 불일치'로 경고하면 진짜 불일치(유니버스·limit)가
                # 이 노이즈에 묻힌다. 실제 슬라이스 사실은 위 로그 한 줄로 남는다.
                "end_date": (_pmax if _slice_note else end_date),
                "universe_opts": {k: v for k, v in universe_opts.items() if v is not None}}
        _pm = panel_meta.verify(cache, request=_req,
                                current_code_sig=ml.FeaturePipeline._feature_code_sig())
        log(panel_meta.format_line(_pm["status"], _pm["diffs"], _pm["meta"]))
        if _pm.get("error"):
            log(f"panel meta 읽기 실패({_pm['error']}) — 빌드 조건 미검증으로 진행")
        if panel_meta.should_fail(_pm["status"], panel_meta.env_strict()):
            raise RuntimeError(
                "panel meta 불일치(PANEL_META_STRICT=1): " + " | ".join(_pm["diffs"]) +
                f"  ({cache}) — 재빌드하거나 --panel 경로를 새로 지정하라.")
        log(f"panel cache 재사용: {df.shape} ({cache})")
        return df, names

    sig_at_start = ml.FeaturePipeline._feature_code_sig()
    pg = ml.connect_pg()
    try:
        codes = select_panel_codes(pg, limit, universe=universe, universe_seed=universe_seed,
                                   log=log, codes_file=codes_file, days=days,
                                   end_date=end_date, **universe_opts)
        log(f"universe[{('codes_file' if codes_file else universe)}]: {len(codes)} 종목 (limit={limit})")
        pipeline = ml.FeaturePipeline(pg_conn=pg)
        end = (datetime.strptime(end_date, "%Y-%m-%d") if end_date
               else datetime.now())
        start = end - timedelta(days=days)
        log(f"빌드 구간: {start.strftime('%Y-%m-%d')} ~ {end.strftime('%Y-%m-%d')}"
            + (" (end_date 고정 — 체크포인트 재개용)" if end_date else ""))
        df = pipeline.build_training_features(
            codes, start.strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"),
            # 체크포인트: 부분 진척을 저장/재개한다. 컨테이너 재생성으로 docker exec 가
            # SIGKILL 되어도(실측 2026-09-25: 30,000/41,893 에서 전량 소실) 다음 실행이 이어받는다.
            checkpoint_path=cache,
            checkpoint_every=int(os.environ.get("PANEL_CK_EVERY", "500")))
        if df is None or len(df) < 100:
            raise RuntimeError("panel build failed")
        base = pipeline.get_feature_names()
        df, available = ml._engineer_features(df, base)
        log(f"panel: {df.shape} features={len(available)}")
    finally:
        try:
            pg.close()
        except Exception:
            pass

    # ⚠ 빌드 중 피처 코드가 바뀌면 **저장하지 않는다**: 앞부분(옛 코드)과 뒷부분(새 코드) 행이
    # 섞이면 결측 패턴이 종목/기간과 상관돼 '종목 식별 증폭' 같은 유사누수가 생긴다(이 역할의
    # 실측 교훈). 리서처가 병행 편집 중일 때 9시간 빌드를 통째로 날리는 대신 명시적으로 실패시킨다.
    sig1 = ml.FeaturePipeline._feature_code_sig()
    if sig_at_start is not None and sig1 is not None and sig_at_start != sig1:
        for suf in (".rows.pkl", ".meta.json"):
            try:
                os.remove(cache + suf)      # 오염된 체크포인트는 버린다(깨끗한 재빌드 유도)
            except OSError:
                pass
        raise RuntimeError(
            f"빌드 중 피처 코드 변경 감지(code_sig {sig_at_start} → {sig1}) — 혼합 패널 방지를 위해 "
            f"저장하지 않음. 피처 작업이 멈춘 뒤 다시 실행하라.")

    os.makedirs(os.path.dirname(cache), exist_ok=True)
    _dates = np.array([str(x) for x in df["date"].tolist()], dtype="U10")
    _codes = np.array([str(x) for x in df["stock_code"].tolist()], dtype="U6")
    np.savez_compressed(
        cache, X=df[available].values.astype(np.float32),
        feature_names=np.array(available),
        dates=_dates,
        codes=_codes,
        price=df["price"].values.astype(np.float64))
    log(f"panel cache 저장: {cache}")
    # RB2/F3 — 사이드카에 '빌드 조건'을 남긴다. 다음 실행이 이 npz 를 재사용할 때
    # 요청 조건(유니버스·구간·종목수)과 현재 피처 코드 서명을 대조해 불일치를 경고한다.
    _last = str(max(_dates)) if len(_dates) else end.strftime("%Y-%m-%d")
    try:
        panel_meta.write_meta(cache, {
            "code_sig": sig_at_start,
            "universe": universe,
            "universe_seed": universe_seed,
            "universe_opts": {k: v for k, v in universe_opts.items() if v is not None},
            "codes_file": (os.path.basename(codes_file) if codes_file else None),
            "codes_sig": _codes_file_sig(codes_file),
            "limit": limit,
            "days": days,
            "end_date": end_date,
            "start_date": start.strftime("%Y-%m-%d"),
            "end_date_actual": _last,
            "n_rows": int(len(df)),
            "n_codes": int(df["stock_code"].nunique()),
            "n_features": int(len(available)),
            "builder": "wf_wave.build_panel",
        })
    except Exception as e:                       # noqa: BLE001 — 메타 실패가 빌드를 죽이지 않게
        log(f"panel meta 저장 실패({type(e).__name__}: {e}) — 빌드는 계속")
    # 성공했으면 체크포인트는 지운다(다음 유니버스 실행이 옛 진척을 물려받지 않도록).
    for suf in (".rows.pkl", ".meta.json"):
        try:
            os.remove(cache + suf)
        except OSError:
            pass
    return df, available


def make_labels(df, kind, horizon, q, thresh=None, label_mask=None, entry=None,
                exit_at=None):
    """라벨 생성. kind: quantile(기본) / relative(시장상대) / smooth / voladj / voladj_smooth / abs_thresh
    / excess / excess_smooth.

    pct(CG610, 2026-12-01) = 같은 거래일 **횡단면 백분위(0~1 연속)**. 이진 분위 라벨은 "오를 확률"만
                 채점하고 **얼마나 오르는지**를 버린다 — 실측(255 OOS 날짜) 점수 top30% 는 중앙값
                 +1.23%p(t 5.60)인데 평균 -0.90%p·상위10% -2.36%p(t -8.75)로 우측 꼬리를 피한다.
                 순위는 같은 날짜 안에서만 매기고(미래 정보 없음) NaN 은 순위에서 빠져 NaN 으로
                 남는다(0 대체 금지). 동순위는 평균순위.

    entry(CG430, 2026-11-22) = 'close'(기본, 현행 비트 동일) | 'next_open'.
                 next_open = **익일 시가 진입** 수익: close(t+k)/open(t+1) − 1.
                 왜: 돈 지표는 익일 시가 진입으로 채점하는데(실주문 가능 시점) 학습 라벨은
                 종가→종가라, 진입 전 오버나이트 갭(살 수 없는 성분)이 목표에 섞여 있다.
                 'open' 열이 패널에 없으면 조용히 폴백하지 않고 실패한다(panel_add_open.py).

    ⚠ 시점정합: 모든 변형은 **앞만** 본다(선행수익 shift(-k), 후행변동성 rolling).
    smooth     = 선행 1~h일 수익률의 평균 — 5일 보유와 정합, 라벨 잡음 축소.
    voladj     = 선행 h일 수익률 ÷ 후행 20일 실현변동성(위험조정, 표준 관행).
    abs_thresh = **절대** 임계 라벨 — 선행 h일 수익률 >= thresh(예 +0.02) 를 1, 그 밖을 0.
                 분위(quantile)와 달리 중간 분위를 버리지 않아 행 도메인이 넓고,
                 양성률이 시장 국면에 따라 변한다(돈 지표와 같은 절대 단위 — CG107).
    excess/excess_smooth = 같은 거래일 **동일가중 평균 대비 초과** 선행수익(CG240, 실험 A/B 전용).
                 학습 목표를 돈 지표(그날 체결가능 풀평균 대비 초과)와 같은 축으로 맞출 때 쓴다.
                 현재 생산 라벨은 절대수익 분위(quantile/smooth)이며 이 값이 기본 경로를 바꾸지 않는다.
    label_mask(quantile 전용, CG324) = 분위 **기준 모집단**을 지정하는 bool 배열(df 행 정렬).
                 마스크 밖 행도 라벨은 받는다(문턱 계산에서만 빠진다) → 행 도메인이 보존된다.
                 None 이면 기존 경로와 비트 동일(회귀 없음).
    exit_at(CG529, 2026-11-27) = 'close'(기본, 현행 비트 동일) | 'next_open'.
                 next_open = **익일 시가 청산** 수익: open(t+h)/close(t) − 1. 실 청산창
                 (익일 09:00~09:10)과 목표를 일치시키는 arm 전용. entry='next_open' 과
                 동시 사용 금지. 'open' 열이 없으면 조용히 폴백하지 않고 실패한다.
    """
    price = df.groupby("stock_code", sort=False)["price"]
    # CG430: 진입가(분모) — 기본은 종가(현행 비트 동일). next_open 이면 익일 시가.
    _entry = (entry or "close").lower()
    den = None
    if _entry in ("next_open", "open"):
        if "open" not in df.columns:
            raise RuntimeError(
                "entry=next_open 라벨에는 패널 'open' 열이 필요하다 "
                "(scripts/panel_add_open.py 로 만든 패널을 쓰라 — 조용한 폴백 금지)")
        den = df.groupby("stock_code", sort=False)["open"].shift(-1).astype(float)
        den = den.where(den > 0)          # 0/음수 → NaN(라벨 결측, 대체 금지)
    if den is not None:
        den_ = den
        if kind in ("smooth", "voladj_smooth", "excess_smooth", "excess_smooth_thresh"):
            acc = None
            for k in range(1, horizon + 1):
                r = price.shift(-k) / den_ - 1.0
                acc = r if acc is None else acc + r
            ret = acc / float(horizon)
        else:
            ret = price.shift(-horizon) / den_ - 1.0
    elif kind in ("smooth", "voladj_smooth", "excess_smooth", "excess_smooth_thresh"):
        acc = None
        for k in range(1, horizon + 1):
            r = price.transform(lambda s, _k=k: s.shift(-_k) / s - 1.0)
            acc = r if acc is None else acc + r
        ret = acc / float(horizon)
    else:
        ret = price.transform(lambda s: s.shift(-horizon) / s - 1.0)
    _exit = (exit_at or "close").lower()
    if _exit in ("next_open", "open"):
        if _entry in ("next_open", "open"):
            raise RuntimeError("entry='next_open' 과 exit_at='next_open' 을 함께 쓸 수 없다")
        if "open" not in df.columns:
            raise RuntimeError(
                "exit_at='next_open' 라벨에는 패널 'open' 열이 필요하다 "
                "(scripts/panel_add_open.py 로 만든 패널을 쓰라 — 조용한 폴백 금지)")
        if kind in ("smooth", "voladj_smooth", "excess_smooth", "excess_smooth_thresh"):
            raise RuntimeError(f"exit_at='next_open' 은 스무딩 라벨({kind})과 함께 쓸 수 없다")
        _num = df.groupby("stock_code", sort=False)["open"].shift(-horizon).astype(float)
        _num = _num.where(_num > 0)
        ret = _num / df["price"].astype(float) - 1.0
    if kind in ("voladj", "voladj_smooth"):
        vol = price.transform(
            lambda s: s.pct_change().rolling(20, min_periods=10).std())
        # 변동성 0/결측 → 라벨 결측(보수적: 추정 불가 구간은 학습에서 제외된다).
        ret = ret / vol.replace(0.0, np.nan)
    day = df["date"]
    if kind in ("excess", "excess_smooth", "excess_thresh", "excess_smooth_thresh"):
        # CG240(2026-11-13): 당일 횡단면 **동일가중 평균을 빼서** 초과수익 라벨을 만든다.
        # 왜: 지금까지 라벨은 전부 절대수익 분위인데, 돈 지표(체결가능 순기대)는 그날 살 수
        # 있었던 풀의 평균 대비 초과를 잰다 → 학습 목표가 '시장이 다 오른 날'을 종목 신호로
        # 배우게 된다(CG103 실측: arm 이 세션 풀평균을 못 넘었다). 라벨만 demean 하고
        # 패널·폴드·시드·HP 는 대조군과 동일하게 둔다. NaN 은 demean 후에도 NaN(그날 평균에서 제외).
        # ⚠ 주의(실측 정리): demean 은 **날짜별 상수 이동**이므로 그 위에 분위(quantile) 라벨을
        #   씌우면 순서가 보존돼 절대수익 분위 라벨과 **비트 동일**해진다(축이 아니라 no-op).
        #   그래서 실제 실험 arm 은 절대 초과 문턱(excess_thresh)을 쓴다 — 그건 분위와 달리
        #   '그날 평균을 넘었는가'를 직접 재므로 행 도메인도 양성률도 달라진다.
        ret = ret - ret.groupby(day).transform("mean")
    if kind in ("excess_thresh", "excess_smooth_thresh"):
        # 초과수익 절대문턱 라벨(CG240): demean 된 선행수익 >= thresh(보통 0.0 = '그날 풀평균을 이겼다').
        # excess_smooth_thresh 는 대조군(smooth 라벨)과 **같은 스무딩** 위에서 분위 대신 초과문턱만 바꾼다
        # → 두 arm 의 차이가 라벨 규칙 하나로 고정된다(스무딩 교란 없음).
        if thresh is None:
            raise RuntimeError("excess_thresh 라벨에는 thresh 가 필요하다(예 0.0 = 당일 평균 초과)")
        r = np.asarray(ret, dtype=float)
        return np.where(np.isnan(r), np.nan, np.where(r >= float(thresh), 1.0, 0.0))
    if kind == "abs_thresh":
        # 절대 임계 라벨(CG107): 중간 분위를 버리지 않는다 → 행 도메인 = 수익률이 계산된 전 행.
        # 미지원 kind 는 조용히 quantile 로 떨어지지 않도록 여기서 명시적으로만 처리한다.
        if thresh is None:
            raise RuntimeError("abs_thresh 라벨에는 thresh(절대 임계, 예 +0.02) 가 필요하다")
        r = np.asarray(ret, dtype=float)
        y = np.where(np.isnan(r), np.nan, np.where(r >= float(thresh), 1.0, 0.0))
        return y
    if kind == "pct":
        y = ret.groupby(day).rank(pct=True, method="average")
        y[ret.isna()] = np.nan
        return y.values
    if kind == "relative":
        med = ret.groupby(day).transform("median")
        y = (ret > med).astype(float)
        y[ret.isna()] = np.nan
        return y.values
    if label_mask is not None:
        # CG324(2026-11-18): 분위 **기준 모집단**만 바꾼다 — 돈 지표가 살 수 있다고 보는 행
        # (당일등락 < +25% & 거래대금 ≥ 10억)으로 그날의 hi/lo 를 계산하고, 라벨 부여는 전행에
        # 그대로 한다. 왜: 지금 분위는 '상한가로 못 사는 행'까지 모집단에 넣어 문턱을 끌어올린다
        # → 학습 목표가 평가(체결가능) 분포와 어긋난다. 행을 지우지 않으므로 폴드 AUC 의 행
        # 도메인이 대조군과 동일해 Δ 가 비교 가능하다(테스트 도메인 보존).
        m = np.asarray(label_mask, dtype=bool)
        if m.shape[0] != len(df):
            raise RuntimeError(f"label_mask 길이 {m.shape[0]} ≠ 패널 행 {len(df)}")
        ref = ret.where(pd.Series(m, index=df.index))
    else:
        ref = ret
    hi = ref.groupby(day).transform(lambda s: s.quantile(1 - q))
    lo = ref.groupby(day).transform(lambda s: s.quantile(q))
    y = pd.Series(np.nan, index=df.index, dtype=float)
    y[ret > hi] = 1.0
    y[ret < lo] = 0.0
    return y.values


def universe_report(limit=200, seed=0):
    """유니버스 배선 검증 리포트 — **DB 조회만** 한다(패널 빌드 없음).

    왜(2026-09-28, CG10 선행조건): 스윕 유니버스(curated: KOSDAQ·코드순·최소 50일)와 프로덕션
    학습 유니버스(prod: ETF/ETN 제외·최근데이터순·200종목·seed 셔플)가 실제로 어떻게 다른지를
    DB 수준에서 먼저 확인한다. 15시간짜리 패널 빌드를 띄우기 전에 'KOSPI 가 섞여 나오는가 ·
    교집합이 얼마인가'를 수 초에 판정하는 것이 목적이다.
    """
    pg = ml.connect_pg()
    out = {}
    try:
        for name in ("curated", "prod"):
            codes = select_panel_codes(pg, limit, universe=name, universe_seed=seed, log=ml.log)
            cur = pg.cursor()
            cur.execute(
                "SELECT market, COUNT(*) FROM stocks WHERE stock_code = ANY(%s) GROUP BY market",
                (list(codes),))
            mix = {m: int(c) for m, c in cur.fetchall()}
            cur.execute(
                "SELECT COUNT(*) FROM stocks WHERE stock_code = ANY(%s) AND instrument_type <> 'STOCK'",
                (list(codes),))
            non_stock = int(cur.fetchone()[0])
            cur.close()
            out[name] = {"n": len(codes), "market_mix": mix, "non_stock": non_stock,
                         "codes": list(codes)}
            ml.log(f"[{name}] n={len(codes)} 시장={mix} 비주식={non_stock}")
    finally:
        try:
            pg.close()
        except Exception:
            pass

    a = set(out["curated"]["codes"])
    c = set(out["prod"]["codes"])
    inter = a & c
    ml.log(f"교집합 {len(inter)}/{limit} ({len(inter) / max(1, limit) * 100:.1f}%) "
           f"· curated 전용 {len(a - c)} · prod 전용 {len(c - a)}")
    out["overlap"] = {"n": len(inter), "ratio": round(len(inter) / max(1, limit), 4)}
    out["kospi_in_prod"] = int(out["prod"]["market_mix"].get("KOSPI", 0))
    print(json.dumps({k: v for k, v in out.items()}, ensure_ascii=False))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=420)
    # 구간 끝을 고정한다(기본: 실행 시각). 긴 패널 빌드를 여러 밤에 걸쳐 재개하려면 필수 —
    # end_date 가 매일 밀리면 체크포인트가 매번 무효화된다(wf_wave.build_panel 주석 참조).
    ap.add_argument("--end-date", default=None,
                    help="빌드 구간 끝 날짜 YYYY-MM-DD (기본: 실행 시각)")
    ap.add_argument("--limit", type=int, default=50)
    # ── 유니버스 경로 (2026-09-28 CG10 배선) ────────────────────────────────────
    # curated(기본·현행 = train_curated._select_universe) vs prod(프로덕션 챔피언 학습기와
    # **같은 함수** app.training.universe.select_training_universe: ETF/ETN 제외·최근데이터순·
    # 200종목·seed 셔플). 기본값은 현행 유지 — 기존 패널·기준선의 재현성이 깨지면 안 된다.
    ap.add_argument("--universe", default="curated", choices=["curated", "prod"],
                    help="curated(현행 기본) | prod(프로덕션 200종목 규칙)")
    ap.add_argument("--universe-seed", type=int, default=0,
                    help="prod 유니버스 셔플 시드(프로덕션 학습기와 동일하게 0)")
    ap.add_argument("--universe-report", action="store_true",
                    help="패널을 빌드하지 않고 **유니버스 코드만** 조회해 보고(DB 전용 검증)")
    # 고정 코드집합 경로(2026-12-03 CG644): 수집기(minute_cover_codes --include-panel)와 같은
    # 코드집합으로 실험 패널을 만든다. 기본 None = 현행 경로 그대로(비트동일).
    # ⚠ --panel 새 경로 필수 — 기본 파일명을 덮으면 기준선 대조군이 사라진다.
    ap.add_argument("--codes-file", default=None,
                    help="고정 코드 목록(한 줄 1코드) — 실험 전용 유니버스(프로덕션 규칙 불변)")
    # ── 캐시 파일명 (2026-09-28 CG10 배선) ──────────────────────────────────────
    # 캐시는 **파일명으로만** 구분된다. 기본값은 현행(panel_{days}.npz)이지만, 유니버스를
    # 바꾼 실행은 반드시 새 파일명을 써야 한다 — 안 그러면 기준선 패널을 덮어 **대조군이
    # 사라진다**(과거 U1 계열에서 실제로 위험했던 지점). 그래서 prod + 기본 파일명은 거부한다.
    ap.add_argument("--panel", default=None,
                    help="패널 캐시 경로 (기본 /app/app/models/wf/panel_{days}.npz)")
    ap.add_argument("--folds", type=int, default=5)
    ap.add_argument("--seeds", type=int, default=5)
    ap.add_argument("--smoke", action="store_true")
    # 요약 JSON 경로를 지정할 수 있게 한다(기본 /app/reports/overnight/wf_wave_summary.json).
    # 왜(2026-10-03): 구동기 `summary_path("wf_wave_summary", cmd)` 가 고정 경로를 쓰므로, 여러
    # wf_wave 런을 서로 다른 파일로 남기려면 이 플래그가 필요하다(같은 파일을 덮어 다른 실험의
    # 산출물을 잃는 것을 막는다 — champion_robust_eval 의 --out 과 같은 이유).
    ap.add_argument("--summary-out", default=None,
                    help="요약 JSON 경로 (기본 /app/reports/overnight/wf_wave_summary.json)")
    args = ap.parse_args()

    if args.universe_report:
        # DB 조회만으로 유니버스 배선을 검증한다(패널 빌드 없이 수 초) — CG10 의 선행 조건.
        ml.set_exp_log("wf_universe_report")
        return universe_report(args.limit, args.universe_seed)

    if args.smoke:
        args.days, args.limit, args.folds, args.seeds = 90, 8, 2, 1
        cache = "/app/app/models/wf/panel_smoke.npz"
        results_path = "/app/reports/overnight/wf_wave_smoke.jsonl"
        summary_path = "/app/reports/overnight/wf_wave_smoke_summary.json"
        cfgs = [dict(CONFIGS[0], horizon=3, select="top10")]
    else:
        cache = args.panel or f"/app/app/models/wf/panel_{args.days}.npz"
        # prod 유니버스 + 기본 파일명 조합은 **기준선 패널 덮어쓰기** 사고를 낸다 → 거부.
        if (args.universe == "prod" or args.codes_file) and not args.panel:
            print("거부: --universe prod / --codes-file 은 --panel 새 경로가 필수다 "
                  "(기본값이면 기준선 패널을 덮어 대조군이 사라진다). "
                  "예: --panel /app/app/models/wf/panel_prod200.npz")
            return 2
        results_path = "/app/reports/overnight/wf_wave.jsonl"
        summary_path = args.summary_out or "/app/reports/overnight/wf_wave_summary.json"
        cfgs = CONFIGS

    ml.set_exp_log("wf_wave")
    ml.log(f"wf_wave start KST={ml.now_kst().isoformat(timespec='seconds')} "
           f"days={args.days} limit={args.limit} folds={args.folds} seeds={args.seeds}")
    df, names = build_panel(cache, args.limit, args.days, log=ml.log,
                            end_date=args.end_date, universe=args.universe,
                            universe_seed=args.universe_seed,
                            codes_file=args.codes_file)
    base_names = [n for n in names if n in df.columns]
    all_dates = sorted(df["date"].astype(str).unique())
    ml.log(f"panel rows={len(df)} dates={len(all_dates)} "
           f"({all_dates[0]} ~ {all_dates[-1]})")

    tc.select_curated_features = lambda n, a=False: list(n)

    results = []
    for cfg in cfgs:
        exp_id = cfg["id"]
        recipe = cfg.get("recipe", BASE["recipe"])
        out_dir = os.path.join("/app/app/models/wf", exp_id)
        os.makedirs(out_dir, exist_ok=True)
        rec = {"exp": exp_id, "desc": cfg["desc"], "ts": ml.now_iso(),
               "status": "failed", "folds": {}}
        ml.log(f"=== {exp_id}: {cfg['desc']} ===")
        try:
            y = make_labels(df, "quantile", cfg["horizon"], cfg["q"])
            d = df.copy()
            d["_y"] = y
            # 라벨 참조일 기준 purge(실측 2026-09-25: 달력 h일 purge 는 갭 종목의 학습 라벨이
            # 테스트 구간 가격을 참조하는 행을 남긴다 — wf_label_sweep 에서 5폴드 22행 확인).
            d["_ref"] = df.groupby("stock_code", sort=False)["date"].shift(-cfg["horizon"])
            d = d[~pd.isna(d["_y"])]
            dd = sorted(d["date"].astype(str).unique())
            n = len(dd)
            step = n // (args.folds + 1)
            fold_means, fold_ens = [], []
            for i in range(1, args.folds + 1):
                cut = dd[step * i - 1]
                nxt = dd[min(n - 1, step * (i + 1) - 1)]
                h = cfg["horizon"]
                purge = set(dd[max(0, step * i - h):step * i])
                tr = d[(d["date"] <= cut) & (~d["date"].isin(purge))]
                if "_ref" in tr.columns:
                    _bad = np.greater_equal(np.asarray(tr["_ref"].astype(str).values),
                                            np.asarray(dd[step * i]))
                    if _bad.any():
                        ml.log(f"  {exp_id} fold{i}: 라벨 참조일 purge {int(_bad.sum())}행 제거")
                        tr = tr[np.logical_not(_bad)]
                te = d[(d["date"] > cut) & (d["date"] <= nxt)]
                if min(len(tr), len(te)) < 100:
                    ml.log(f"  {exp_id} fold{i}: 표본 부족(tr={len(tr)} te={len(te)}), 건너뜀")
                    continue
                Xtr = np.nan_to_num(tr[base_names].values.astype(np.float32), nan=0.0)
                ytr = tr["_y"].values.astype(int)
                Xte = np.nan_to_num(te[base_names].values.astype(np.float32), nan=0.0)
                yte = te["_y"].values.astype(int)
                cols = np.std(Xtr, axis=0) > 0
                fn = [f for f, m in zip(base_names, cols) if m]
                Xtr, Xte = Xtr[:, cols], Xte[:, cols]
                idx, sel_desc = subset(fn, cfg["select"], Xtr, ytr)
                sel = [fn[j] for j in idx]
                aucs, probs = [], []
                for seed in range(args.seeds):
                    a, m_aucs, cur, ens = ml.train_seed(
                        Xtr[:, idx], None, Xte[:, idx], ytr, None, yte, sel,
                        out_dir, seed, recipe["lr"], recipe["depth"],
                        recipe["n_estimators"], True, None)
                    aucs.append(float(a))
                    try:
                        p = np.asarray(ens.predict(Xte[:, idx]), dtype=float)
                        probs.append(p[:, -1] if p.ndim > 1 else p)
                    except Exception:
                        pass
                ens_auc = None
                if probs:
                    from sklearn.metrics import roc_auc_score
                    ens_auc = float(roc_auc_score(yte, np.mean(np.vstack(probs), axis=0)))
                fold_means.append(float(np.mean(aucs)))
                if ens_auc:
                    fold_ens.append(ens_auc)
                rec["folds"][f"fold{i}"] = {
                    "train_rows": int(len(ytr)), "test_rows": int(len(yte)),
                    "test_from": str(te["date"].min()), "test_to": str(te["date"].max()),
                    "mean": float(np.mean(aucs)), "std": float(np.std(aucs, ddof=1)),
                    "ens_pred_auc": ens_auc, "n_features": len(sel),
                    "up_rate": float(np.mean(yte))}
                ml.log(f"  {exp_id} fold{i}: train={len(ytr)} test={len(yte)} "
                       f"({te['date'].min()}~{te['date'].max()}) mean={np.mean(aucs):.4f} "
                       f"ens={ens_auc if ens_auc is None else round(ens_auc, 4)} "
                       f"feat={len(sel)}")
            if fold_means:
                rec.update({"status": "ok", "fold_mean": float(np.mean(fold_means)),
                            "fold_std": float(np.std(fold_means, ddof=1)),
                            "fold_min": float(np.min(fold_means)),
                            "fold_max": float(np.max(fold_means)),
                            "ens_mean": float(np.mean(fold_ens)) if fold_ens else None,
                            "n_folds_run": len(fold_means)})
                ml.log(f"RESULT {exp_id} fold평균={rec['fold_mean']:.4f} "
                       f"±{rec['fold_std']:.4f} (min {rec['fold_min']:.4f} / "
                       f"max {rec['fold_max']:.4f}) ens평균="
                       f"{rec['ens_mean'] if rec['ens_mean'] is None else round(rec['ens_mean'], 4)}")
        except Exception as e:
            rec["error"] = f"{type(e).__name__}: {e}"
            ml.log(f"FAIL {exp_id}: {e}")
            ml.log(traceback.format_exc(), raw=True)
        results.append(rec)
        with open(results_path, "a") as f:
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    ok = [r for r in results if r.get("status") == "ok"]
    best = max(ok, key=lambda r: r["fold_mean"]) if ok else None
    with open(summary_path, "w") as f:
        json.dump({"finished_at": ml.now_iso(), "config": vars(args),
                   "best": best, "results": results}, f, ensure_ascii=False, indent=2)
    ml.log(f"wf_wave done. best={best['exp'] if best else None} "
           f"fold_mean={best['fold_mean'] if best else None}")
    print(json.dumps({"all": [{"exp": r["exp"], "fold_mean": r.get("fold_mean"),
                               "fold_std": r.get("fold_std"),
                               "fold_min": r.get("fold_min"),
                               "fold_max": r.get("fold_max"),
                               "ens_mean": r.get("ens_mean"),
                               "desc": r["desc"]} for r in results]},
                     ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
