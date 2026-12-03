#!/usr/bin/env python3
"""analyist_dd → trader-agent 피드 스냅샷 발행 (trader-agent/FEED_CONTRACT.md 준수).

무엇을: 종가/스윙/단타 스크리너 산출물(reports/*_latest.json)을 계약 형식
        (data/feed/screener_latest.json)으로 합쳐 원자적으로 교체한다.
왜:     trader-agent 의 ScreenerFeedClient 가 이 URL/파일만 폴링한다. 계약을 벗어나면
        (신선도·가격·점수 누락) 엔진 게이트가 후보를 조용히 버린다.
        daytrading(2026-10-07 추가, docs/spec_daytrading_feed.md): 피드 candidates 에
        daytrading 키가 없어 트레이더가 단타 후보를 평가조차 못 했다(저널 실측 2026-10-07:
        decisions = swing 2,483건 · daytrading 0건). sources 에 "daytrading" 을 추가해
        reports/daytrading_latest.json(daytrading_screener --json-out 산출물)을 발행한다.
        실측 조회: data/feed/screener_latest.json 의 candidates 키는 {close, swing} 뿐
        (2026-10-07T14:40 발행본), reports/daytrading_latest.json 은 아직 존재하지 않음.
        엣지 점수(2026-11-17 추가, docs/spec_feed_edge_score.md): 각 후보에
        edge_score/edge_factors/atr_pct/edge_reason 4키를 **추가**한다(기존 키 불변).
        market_data 최근 40거래일을 한 번의 배치 쿼리로 읽어 scripts/edge_stack.py 의
        compute_edge() 로 계산한다. 이력 부족·DB 실패는 edge_score=null 로 fail-open.
        --edge-score/--no-edge-score 로 켜고 끈다(기본 on).

계약 준수 포인트:
- generated_at 은 발행 시각(KST, tz 포함 ISO-8601) — 과거 값 재사용 시 전 후보 차단
- 전략별 키 분리: close / swing / daytrading (섞지 않는다)
- daytrading 점수는 0~100 복합점수 → score_kind="composite" 로 발행하고 calibrated_prob
  변환은 하지 않는다(모델 확률은 model_prob 필드로 분리 보존 — spec §1)
- close_price 는 주문 지정가로 그대로 쓰인다 → 누락 시 market_data 최근 종가로 채운다
- score 내림차순 정렬(엔진이 위에서부터 상위 N 만 집행)
- 6자리 숫자 코드만. 위반 항목은 버리고 로그로 남긴다

사용:
    python3 scripts/feed_export.py                 # reports/*_latest.json → data/feed/
    python3 scripts/feed_export.py --dry-run       # 쓰지 않고 검증/분포만 출력
"""
import argparse
import json
import logging
import os
import re
import sys
from datetime import datetime, timedelta, timezone

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if os.path.dirname(os.path.abspath(__file__)) not in sys.path:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


from screener_universe import load_scores, percentile_of  # noqa: E402

from edge_stack import compute_edge  # noqa: E402
try:
    from zoneinfo import ZoneInfo

    KST = ZoneInfo("Asia/Seoul")
except Exception:  # pragma: no cover
    KST = timezone(timedelta(hours=9))

FEED_DIR = os.path.join(PROJ, "data", "feed")
FEED_PATH = os.path.join(FEED_DIR, "screener_latest.json")
CODE_RE = re.compile(r"^\d{6}$")
DEFAULT_SOURCES = {
    "close": os.path.join(PROJ, "reports", "close_latest.json"),
    "swing": os.path.join(PROJ, "reports", "swing_latest.json"),
    "daytrading": os.path.join(PROJ, "reports", "daytrading_latest.json"),
}
STATS_CANDIDATES = [
    os.path.join(PROJ, "data", "reports", "screener_stats.json"),
    os.path.join(PROJ, "reports", "screener_stats.json"),
]

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("feed_export")


def _num(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        v = value.strip().replace(",", "")
        if not v:
            return None
        try:
            return float(v)
        except ValueError:
            return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def load_prev_closes(codes, upto_date=None):
    """market_data에서 종목별 최근 종가 (close_price 누락 보정용)."""
    if not codes:
        return {}
    try:
        import psycopg2
    except ImportError:  # pragma: no cover
        return {}
    host = os.environ.get("POSTGRES_HOST", "127.0.0.1")
    if host in ("postgres", "db"):
        host = "127.0.0.1"
    port = int(os.environ.get("POSTGRES_PORT", "5434") or 5434)
    if port == 5432:
        port = 5434
    try:
        conn = psycopg2.connect(
            host=host, port=port,
            user=os.environ.get("POSTGRES_USER", "stock_user"),
            password=os.environ.get("POSTGRES_PASSWORD", ""),
            dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
            connect_timeout=5,
        )
    except Exception as e:
        logger.warning("DB 연결 실패 — 종가 보정 생략: %s", e)
        return {}
    try:
        cur = conn.cursor()
        if upto_date:
            cur.execute(
                """
                SELECT DISTINCT ON (stock_code) stock_code, close_price
                FROM market_data
                WHERE stock_code = ANY(%s) AND trade_date <= %s
                ORDER BY stock_code, trade_date DESC
                """, (list(codes), upto_date))
        else:
            cur.execute(
                """
                SELECT DISTINCT ON (stock_code) stock_code, close_price
                FROM market_data
                WHERE stock_code = ANY(%s)
                ORDER BY stock_code, trade_date DESC
                """, (list(codes),))
        rows = cur.fetchall()
        cur.close()
        return {str(c): _num(p) for c, p in rows}
    except Exception as e:
        logger.warning("종가 조회 실패 — 보정 생략: %s", e)
        return {}
    finally:
        conn.close()


EDGE_LOOKBACK = 40


def load_edge_bars(codes):
    """후보 전 종목의 최근 40거래일 OHLCV 를 **한 번의 배치 쿼리**로 읽는다(엣지 점수용).

    반환: {stock_code: [날짜 오름차순 dict(open,high,low,close,volume,trading_value)]}
    연결·조회 실패 시 None — 발행은 계속하고 edge_reason="db_error" 로 fail-open 한다
    (스펙 §2). market_data 는 SELECT 전용(스펙 §6).
    """
    if not codes:
        return {}
    try:
        import psycopg2
    except ImportError:  # pragma: no cover
        return None
    host = os.environ.get("POSTGRES_HOST", "127.0.0.1")
    if host in ("postgres", "db"):
        host = "127.0.0.1"
    port = int(os.environ.get("POSTGRES_PORT", "5434") or 5434)
    if port == 5432:
        port = 5434
    try:
        conn = psycopg2.connect(
            host=host, port=port,
            user=os.environ.get("POSTGRES_USER", "stock_user"),
            password=os.environ.get("POSTGRES_PASSWORD", ""),
            dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
            connect_timeout=5,
        )
    except Exception as e:
        logger.warning("DB 연결 실패 — 엣지 점수 생략(fail-open): %s", e)
        return None
    try:
        cur = conn.cursor()

        cur.execute(
            """
            SELECT stock_code, trade_date, open_price, high_price, low_price, close_price,
                   volume, trading_value
            FROM (
                SELECT stock_code, trade_date, open_price, high_price, low_price, close_price,
                       volume, trading_value,
                       ROW_NUMBER() OVER (PARTITION BY stock_code
                                          ORDER BY trade_date DESC) AS rn
                FROM market_data
                WHERE stock_code = ANY(%s)
            ) w
            WHERE rn <= %s
            ORDER BY stock_code, trade_date ASC
            """, (list(codes), EDGE_LOOKBACK))
        rows = cur.fetchall()
        cur.close()
        bars = {}
        for code, _trade_date, o, h, l, c, v, tv in rows:
            bars.setdefault(str(code), []).append({
                "open": _num(o), "high": _num(h), "low": _num(l),
                "close": _num(c), "volume": _num(v), "trading_value": _num(tv),
            })
        return bars
    except Exception as e:
        logger.warning("엣지 바 조회 실패 — 생략(fail-open): %s", e)
        return None
    finally:
        conn.close()


def load_today_extremes(codes):
    """당일 분봉에서 종목별 (고가, 시가)를 읽는다 — 추격 금지 게이트의 입력.

    WHY(2026-12-03): 후보에 day_high 가 없어 트레이더의 off_high_pct 가 늘 None 이었고
    "당일 고점 부근에서 사는" 추격 진입이 걸러지지 않았다. 310200 애니플러스는 진입가가
    그 순간 고점(off_high 0.0%)이었는데도 통과했다. 조회 실패는 빈 dict(fail-open) —
    피드 발행이 게이트 입력 때문에 죽는 것이 더 나쁘다.
    """
    if not codes:
        return {}
    try:
        import psycopg2
    except ImportError:  # pragma: no cover
        return {}
    if not os.environ.get("POSTGRES_PASSWORD"):
        # 2026-12-03 실측: 크론은 .env 를 로드하지만 수동 실행·도구 호출에서는 빠져
        # "no password supplied" 로 조용히 비어버렸다. 없을 때만 직접 읽는다.
        try:
            with open(os.path.join(os.path.dirname(os.path.dirname(
                    os.path.abspath(__file__))), ".env"), encoding="utf-8") as fh:
                for line in fh:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))
        except OSError as exc:
            logger.warning("환경변수 로드 실패 — 추격 입력 생략(fail-open): %s", exc)
            return {}
    host = os.environ.get("POSTGRES_HOST", "127.0.0.1")
    if host in ("postgres", "db"):
        host = "127.0.0.1"
    port = int(os.environ.get("POSTGRES_PORT", "5434") or 5434)
    if port == 5432:
        port = 5434
    try:
        conn = psycopg2.connect(host=host, port=port,
                                user=os.environ.get("POSTGRES_USER", "stock_user"),
                                password=os.environ.get("POSTGRES_PASSWORD", ""),
                                dbname=os.environ.get("POSTGRES_DB", "stock_trading"),
                                connect_timeout=5)
    except Exception as e:
        logger.warning("당일 고저 조회 연결 실패 — 추격 입력 생략(fail-open): %s", e)
        return {}
    try:
        cur = conn.cursor()
        cur.execute(
            """
            SELECT stock_code,
                   MAX(high_price)::float8 AS day_high,
                   (ARRAY_AGG(open_price ORDER BY time))[1]::float8 AS day_open
            FROM minute_bars_unified
            WHERE trade_date = CURRENT_DATE AND stock_code = ANY(%s)
            GROUP BY stock_code
            """,
            (list(codes),),
        )
        out = {}
        for code, high, opn in cur.fetchall():
            if high and high > 0:
                out[str(code)] = (float(high), float(opn) if opn and opn > 0 else None)
        cur.close()
        return out
    except Exception as e:
        logger.warning("당일 고저 조회 실패 — 생략(fail-open): %s", e)
        return {}
    finally:
        conn.close()


def attach_edge_scores(items, edge_bars):
    """후보 item 에 엣지 키 4개를 **추가**한다(기존 키 삭제·의미변경 없음 — 스펙 §2/§6).

    edge_bars 가 None(DB 실패)이면 전부 edge_reason="db_error", 종목별 이력이 없으면
    "no_history", compute_edge 의 퇴화 판정("degenerate")도 그대로 전달한다.
    모든 경우 edge_score 는 null 이고 발행은 계속된다(fail-open).
    """
    for item in items:
        if edge_bars is None:
            item["edge_score"] = None
            item["edge_factors"] = {}
            item["atr_pct"] = None
            item["edge_reason"] = "db_error"
            continue
        bars = edge_bars.get(str(item.get("stock_code")))
        if not bars:
            item["edge_score"] = None
            item["edge_factors"] = {}
            item["atr_pct"] = None
            item["edge_reason"] = "no_history"
            continue
        res = compute_edge(bars)
        item["edge_score"] = res["edge_score"]
        item["edge_factors"] = res["edge_factors"]
        item["atr_pct"] = res["atr_pct"]
        item["edge_reason"] = res["edge_reason"]


UNIVERSE_TEMPLATES = {



    "swing": [
        os.path.join(PROJ, "reports", "swing_universe_{date}.json"),
    ],
}


def load_universe(screener, dates):
    """스크리너 전체 스코어 유니버스 → {code: confidence}. 없으면 빈 dict(추정하지 않는다)."""
    for template in UNIVERSE_TEMPLATES.get(screener, []):
        for date in [d for d in dates if d]:
            path = template.format(date=str(date)[:10])
            if not os.path.exists(path):
                continue
            dist = load_scores(path)
            if dist:
                logger.info("[%s] 유니버스 %d종목 로드: %s", screener, len(dist), path)
                return dist
    return {}


def _signal_date(value, fallback=None):
    """signal_date 를 date 로 파싱 (실패하면 fallback, 없으면 None)."""
    for candidate in (value, fallback):
        text = str(candidate or "").strip()
        if not text:
            continue
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            try:
                return datetime.strptime(text[:10], "%Y-%m-%d").date()
            except ValueError:
                continue
    return None


def _next_trading_day(day):
    """``day`` 다음 거래일(주말·KRX 휴장일 제외). 캘린더를 못 읽으면 주말만 건너뛴다."""
    cursor = day + timedelta(days=1)
    for _ in range(14):
        if cursor.weekday() < 5 and not is_krx_holiday(cursor):
            return cursor
        cursor += timedelta(days=1)
    return cursor


def valid_until_for(screener, signal_date, publish_dt):
    """후보 만료 시각(ISO-8601, KST) — 소비자가 후보별 신선도를 판단한다.

    계약은 ``generated_at``(발행 시각)만 봤기 때문에, 산출물이 새것이어도
    **종목별 신호가 며칠 전 것인지**는 소비자가 알 수 없었다
    (실측 2026-09-29: close 후보 signal_date=09-23 인데 발행은 09-28 → 3거래일 지난
    패턴이 신선한 것처럼 나갔다).

    * close  : 발행일 15:30 KST — 그날 종가 진입창(14:50-15:25)까지만 유효
    * swing  : signal_date + 5일 15:30 KST (모델 라벨 지평 h5 와 같은 길이)
    * daytrading: 발행일 15:30 KST — close 와 동일한 창. 후보는 직전 거래일 일봉으로
      계산하고 **발행 당일** 매수하므로(실측 2026-10-07 산출물: signal_date=10-06,
      당일 매수 대상) signal_date 가 아니라 발행일에 고정한다. swing 의 else(+5일) 창을
      물려받으면 사흘 전 단타 신호가 신선한 것처럼 나간다.

    15:30 이후 발행(20:30 야간 발행)이면 그 날 15:30 은 이미 과거다 → **다음 거래일**
    15:30 으로 롤오버한다. 실측 2026-12-01: 20:30 발행본의 valid_until 이 12-01T15:30
    이라 태어날 때 만료됐고, 소비자 신선도 게이트가 close·daytrading 40건을 전량
    차단했다(``PRE filter daytrading: 20 -> 0 (stale/blocked 20)``).
    """
    if screener in ("close", "daytrading"):
        base = publish_dt.replace(hour=15, minute=30, second=0, microsecond=0)
        if publish_dt >= base:
            nxt = _next_trading_day(publish_dt.date())
            base = datetime.combine(nxt, datetime.min.time(), tzinfo=KST).replace(
                hour=15, minute=30)
    else:
        anchor = _signal_date(signal_date) or publish_dt.date()
        base = datetime.combine(anchor, datetime.min.time(), tzinfo=KST).replace(
            hour=15, minute=30) + timedelta(days=5)
    return base.isoformat(timespec="seconds")


def build_items(screener, payload, prev_closes, publish_dt=None, universe=None,
                score_mode="native"):
    """스크리너 산출물 → 계약 형식 items (score 내림차순, 잘못된 항목 제외).

    ``score`` 의 **의미**를 ``score_kind`` 로 함께 선언한다(계약 §5):
    모델 확률(calibrated_prob)과 스크리너 점수(screener)는 스케일이 달라서
    소비자의 R1 문턱이 한 값으로 판단하면 경로가 조용히 닫힌다.
    daytrading 은 0~100 복합점수 → ``composite`` 로 선언하고 변환하지 않는다.

    ``universe`` ({code: confidence}) 가 주어지면 후보별 ``rank_pct``(모델 분포 내 백분위)와
    ``universe_size`` 를 붙인다. ``score_mode="rank_pct"`` 면 ``score`` 자체를 백분위로 바꾼다
    (소비자는 ``r1_min_avg_rank_pct`` 또는 기존 점수 문턱으로 판단 — 둘 다 0~100 스케일).
    """
    publish_dt = publish_dt or datetime.now(KST)
    universe = universe or {}
    if screener == "daytrading":


        raw = payload.get("items") or payload.get("candidates") or []
    else:
        raw = payload.get("candidates") or []
    items, dropped = [], []
    for row in raw:
        code = str(row.get("stock_code") or "").strip().lstrip("A")
        if not CODE_RE.match(code):
            dropped.append((code or "?", "6자리 코드 아님"))
            continue
        price = _num(row.get("close_price"))
        if price is None or price <= 0:
            price = prev_closes.get(code)
        if price is None or price <= 0:
            dropped.append((code, "가격 없음(게이트 6 차단 대상)"))
            continue
        conf = None
        if screener == "daytrading":



            score, score_kind = _num(row.get("score")), "composite"
        elif screener == "swing":
            conf = _num(row.get("confidence"))
            if conf is not None and 0 <= conf <= 1:
                score, score_kind = conf * 100.0, "calibrated_prob"
            elif conf is not None:

                score, score_kind = conf, "screener"
            else:
                score, score_kind = _num(row.get("score")), "screener"
        else:
            score, score_kind = _num(row.get("score")), "screener"
        if score is None:
            dropped.append((code, "score 없음(R1/게이트 6 판단 불가)"))
            continue
        score = max(0.0, min(100.0, score))
        signal_date = row.get("signal_date") or payload.get("date") or ""
        item = {
            "stock_code": code,
            "stock_name": row.get("stock_name") or "",
            "close_price": str(int(round(price))),
            "score": round(score, 2),
            "score_kind": score_kind,
            "signal_date": signal_date,
            "valid_until": valid_until_for(screener, signal_date, publish_dt),
            "reason": (row.get("reason") or "").strip(),
        }
        if row.get("rank") is not None:
            item["rank"] = int(_num(row.get("rank")) or 0)
        for extra in ("sector", "volume_surge", "close_strength", "ret_3d_pct",
                      "ret_5d_pct", "day_change_pct", "expected_return", "confidence",
                      "trading_value"):
            if row.get(extra) not in (None, ""):
                item[extra] = row[extra]

        if conf is not None and 0 <= conf <= 1:
            item["ml_prob"] = round(float(conf), 4)
        if payload.get("auc") not in (None, ""):
            item["ml_auc"] = payload.get("auc")




        if screener == "daytrading":
            mp = _num(row.get("model_prob"))
            item["model_prob"] = None if mp is None else round(float(mp), 4)
            for extra in ("slope_permille", "volume_ratio"):
                if row.get(extra) not in (None, ""):
                    item[extra] = row[extra]

        if universe:
            conf_for_rank = conf if (conf is not None and 0 <= conf <= 1) else score / 100.0
            rank_pct = percentile_of(conf_for_rank, list(universe.values()))
            if rank_pct is not None:
                item["rank_pct"] = rank_pct
                item["universe_size"] = len(universe)
                if score_mode == "rank_pct":
                    item["score"] = rank_pct
                    item["score_kind"] = "rank_pct"
        items.append(item)
    items.sort(key=lambda x: x["score"], reverse=True)
    if dropped:
        logger.warning("[%s] 제외 %d건: %s", screener, len(dropped),
                       ", ".join(f"{c}({r})" for c, r in dropped[:8]))
    return items


REGIME_PATH = os.path.join(PROJ, "data", "state", "market_regime.json")
REGIME_MAX_AGE_DAYS = 5


def _load_regime():
    """`data/state/market_regime.json` → feed['regime'] (없거나 오래되면 빈 dict).

    WHY(2026-11-23): 트레이더의 '하락장 수익 보존' 규칙이 국면을 **피드로** 받는다.
    트레이더는 Windows 에서 돌아 WSL 파일을 직접 못 읽으므로, 이미 있는 발행 채널로 싣는다.
    값이 낡았으면 넣지 않는다 — 소비 측은 regime 키 부재를 fail-open(발동 안 함)으로 다룬다.
    """
    try:
        with open(REGIME_PATH, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict) or not d.get("state"):
        return {}
    asof = str(d.get("asof") or "")
    try:
        age = (datetime.now().date() - datetime.strptime(asof, "%Y-%m-%d").date()).days
    except ValueError:
        age = 0
    if age > REGIME_MAX_AGE_DAYS:
        logger.warning("[regime] %s 가 %d일 전 — 발행하지 않는다", asof, age)
        return {}
    return {
        "state": str(d["state"]).lower(),
        "asof": asof,
        "index": d.get("index"),
        "close": d.get("close"),
        "ma20": d.get("ma20"),
        "ret5": d.get("ret5"),
        "reason": d.get("reason"),
        **_index_day_change(),
    }


INDEX_POLL_URL = ("https://polling.finance.naver.com/api/realtime/"
                  "domestic/index/KOSPI,KOSDAQ")


def _index_day_change():
    """당일 지수 등락률(%) — 트레이더의 '시한부 청산 연장' 조건(2026-11-23 사용자 지적).

    WHY: "장이 올랐을 경우"에만 이긴 포지션의 보유를 연장해야 한다. 트레이더는
    Windows 에서 돌아 지수를 직접 못 받으므로 발행 채널로 싣는다. 실패하면 {} 를
    돌려주고 소비 측은 market_up 부재 → 연장 안 함으로 처리한다(fail-safe).
    호출은 발행 때만(1일 3~4회), 응답은 수 KB, 타임아웃 5초.
    """
    if str(os.environ.get("FEED_INDEX_QUOTE", "1")).lower() in ("0", "off", "false"):
        return {}
    try:
        import urllib.request

        req = urllib.request.Request(INDEX_POLL_URL, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:  # noqa: BLE001 — 발행을 막지 않는다
        logger.warning("[regime] 지수 등락률 조회 실패(%s) — market_up 미발행", exc)
        return {}
    out = {}
    for row in payload.get("datas") or []:
        code = str(row.get("itemCode") or "").upper()
        try:
            pct = float(row.get("fluctuationsRatio"))
        except (TypeError, ValueError):
            continue
        level = None
        try:
            level = float(str(row.get("closePrice") or "").replace(",", ""))
        except (TypeError, ValueError):
            level = None
        if code == "KOSPI":
            out["kospi_change_pct"] = pct
            if level:
                out["kospi_level"] = level
        elif code == "KOSDAQ":
            out["kosdaq_change_pct"] = pct
            if level:
                out["kosdaq_level"] = level
    primary = out.get("kosdaq_change_pct")
    if primary is None:
        primary = out.get("kospi_change_pct")
    if primary is not None:
        out["market_up"] = primary > 0
    return out


def load_stats():
    for path in STATS_CANDIDATES:
        if os.path.exists(path):
            try:
                data = json.load(open(path, encoding="utf-8"))
                stats = data.get("screener_stats", data)
                if isinstance(stats, dict) and stats:
                    logger.info("켈리 사전확률 통계 포함: %s", path)
                    return stats
            except Exception as e:
                logger.warning("통계 파일 읽기 실패(%s): %s", path, e)
    return None


HOLIDAY_PATH = os.path.join(PROJ, "data", "krx_holidays.json")


def _record_feed_claim(source_rows, claimed_rows, persisted_rows, note=""):
    """피드 발행 1회의 자기신고(3분리)를 dq_runner_claim 에 남긴다(dq_claim.record_claim 재사용).

    source_rows   : 소스 산출물이 준 후보 행수 합(수신)
    claimed_rows  : build_items 가 만들어낸 행수 합(파서 생성 — 게이트 전)
    persisted_rows: 실제 발행 파일에 든 행수 합(상위N·퇴화·신뢰도 게이트 적용 후)
    발행은 파일 산출이라 DB 없는 환경이 정상이므로, 자기신고 실패는 WARN 만 남기고
    발행을 깨지 않는다(dq_claim 설계 규약: "자기신고 실패가 수집을 깨면 안 된다").
    """
    try:
        from dq_claim import _open_conn, record_claim  # noqa: PLC0415 — psycopg2 지연 import 규약
        conn = _open_conn()
        try:
            record_claim(conn, runner="feed_export", table_name="screener_feed",
                         source_rows=source_rows, claimed_rows=claimed_rows,
                         persisted_rows=persisted_rows, note=note)
        finally:
            conn.close()
    except Exception as e:  # noqa: BLE001
        logger.warning("자기신고(3분리) 기록 실패(%s: %s) — 발행에는 영향 없음",
                       type(e).__name__, e)


def is_krx_holiday(day) -> bool:
    """``data/krx_holidays.json`` 에 그 날짜가 휴장일로 등록돼 있으면 True.

    왜(실측 2026-10-05): 소비자(trader-agent)의 ``market_is_open`` 은 **평일
    09:00-15:30 시계만** 보고 KRX 휴장일을 모른다(``profiles.py`` 주석: "exchange
    holidays are not [handled]"). 개천절 대체공휴일인 오늘 08:30 에 루프 감독기가
    라이브 루프를 띄웠고(pid 14064), 08:30 swing 파이프라인이 date=10-04 로 산출물을
    갱신해 **스크리너 신선도 가드도 통과**했다 → 발행되면 휴장일에 실주문 경로가
    열린다(상위10 평균확률 0.5978 > R1 0.58). 발행측이 휴장일엔 전략을 비워 그
    경로를 닫는다(실행 안전 게이트 #3 의 확장).

    캘린더 파일이 없거나 못 읽으면 False — 발행을 막지 않는다(보수적).
    """
    try:
        with open(HOLIDAY_PATH, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return False
    if isinstance(data, dict):
        data = data.get("holidays") or data.get("dates") or []
    iso = day.isoformat()
    for row in data:
        if isinstance(row, dict):
            row = row.get("date") or row.get("trade_date") or ""
        if str(row)[:10] == iso:
            return True
    return False


def source_age_days(payload, now=None):
    """산출물의 나이(일) — ``generated_at`` 을 우선하고 ``date`` 는 폴백.

    왜: ``date`` 는 '거래 기준일'이라 00:00 KST 로 해석된다 → 실제 생성 시각보다
    최대 하루 앞서 계산돼 **주말 경계에서 전략이 통째로 비었다**. 실측 2026-11-23 08:20:
    close 산출물(generated_at 11-20T14:40 KST)이 date(11-20T00:00) 기준 **3.34일**로
    잡혀 문턱 3.0 에 걸려 close 20건이 빈 리스트로 발행됐다(실제 나이 2.74일).
    생성 시각을 알 수 있으면 그 값을 쓰고, 없을 때만 date 로 폴백한다(보수적 유지).
    """
    stamp = payload.get("generated_at") or payload.get("date")
    if not stamp:
        return None
    try:
        dt = datetime.fromisoformat(str(stamp).replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=KST)
    return ((now or datetime.now(KST)) - dt).total_seconds() / 86400.0


def main(argv=None):
    ap = argparse.ArgumentParser(description="trader-agent 피드 스냅샷 발행")
    ap.add_argument("--close", default=DEFAULT_SOURCES["close"])
    ap.add_argument("--swing", default=DEFAULT_SOURCES["swing"])
    ap.add_argument("--daytrading", default=DEFAULT_SOURCES["daytrading"],
                    help="단타 산출물(daytrading_screener --json-out) 경로")
    ap.add_argument("--output", default=FEED_PATH)
    ap.add_argument("--dry-run", action="store_true", help="쓰지 않고 검증/분포만 출력")
    ap.add_argument("--no-stats", action="store_true", help="scoring_summary 생략")
    ap.add_argument("--max-source-age-days", type=float, default=3.0,
                    help="스크리너 산출물이 이보다 오래되면 해당 전략을 비워 발행(기본 3일)")
    ap.add_argument("--allow-degenerate-scores", action="store_true",
                    help="점수 퇴화(대부분 동일값) 항목도 그대로 발행")
    ap.add_argument("--max-items", type=int, default=20,
                    help="전략별 발행 상위 N (점수 내림차순, 기본 20)")
    ap.add_argument("--min-items", type=int, default=3,
                    help="퇴화 항목 제거 후 이보다 적으면 그 전략을 비운다(기본 3)")
    ap.add_argument("--degenerate-ratio", type=float, default=0.8,
                    help="한 점수가 이 비율 이상을 차지하면 퇴화로 보고 그 항목만 제외(기본 0.8)")
    ap.add_argument("--min-swing-confidence", type=float, default=0.5,
                    help="swing 후보의 최소 confidence (기본 0.5). 모델이 하락 우위로 평가한"
                         " 종목(확률<0.5)을 매수하지 않도록 기본값에서 잘라낸다."
                         " 0 으로 두면 필터 없음.")
    ap.add_argument("--swing-score-mode", choices=("native", "rank_pct"), default="native",
                    help="swing 점수 스케일. native=확률×100(기본). rank_pct=모델 분포 내 "
                         "백분위(0~100)로 바꿔 발행 — 문턱이 분포 이동에 강건해진다. "
                         "reports/swing_universe_<date>.json 이 있을 때만 동작한다.")
    ap.add_argument("--ignore-holiday", action="store_true",
                    help="KRX 휴장일이어도 정상 발행(기본: 휴장일엔 전략을 비운다)")
    ap.add_argument("--edge-score", dest="edge_score", action="store_true", default=True,
                    help="후보마다 엣지 점수(7요인, spec_feed_edge_score.md)를 계산해 부착(기본 on)")
    ap.add_argument("--no-edge-score", dest="edge_score", action="store_false",
                    help="엣지 점수 부착을 끈다")
    args = ap.parse_args(argv)

    publish_date = datetime.now(KST).date()
    holiday = is_krx_holiday(publish_date) and not args.ignore_holiday
    if holiday:
        logger.warning("KRX 휴장일(%s) — 모든 전략을 빈 리스트로 발행한다 "
                       "(소비자는 휴장 달력이 없어 신선한 피드면 매수를 시도한다): %s",
                       publish_date.isoformat(), HOLIDAY_PATH)

    sources = {"close": args.close, "swing": args.swing, "daytrading": args.daytrading}
    payloads = {}
    for key, path in sources.items():
        if holiday:
            continue
        if not os.path.exists(path):
            logger.warning("[%s] 산출물 없음: %s (이 전략은 빈 리스트로 발행)", key, path)
            continue
        try:
            payload = json.load(open(path, encoding="utf-8"))
        except Exception as e:
            logger.error("[%s] 읽기 실패: %s", key, e)
            continue


        stamp = payload.get("generated_at") or payload.get("date")
        age_days = source_age_days(payload)
        if age_days is not None and age_days > args.max_source_age_days:
            logger.warning("[%s] 산출물이 %.1f일 지났다(> %.1f일) — 이 전략은 빈 리스트로 발행: %s",
                           key, age_days, args.max_source_age_days, path)
            continue
        if age_days is not None:
            logger.info("[%s] 산출물 기준일 %s (%.2f일 전)", key, stamp, age_days)
        payloads[key] = payload

    codes = set()
    for p in payloads.values():
        for row in (p.get("candidates") or p.get("items") or []):
            c = str(row.get("stock_code") or "").strip().lstrip("A")
            if CODE_RE.match(c):
                codes.add(c)
    upto = max((p.get("date") for p in payloads.values() if p.get("date")), default=None)
    prev_closes = load_prev_closes(codes, upto)


    edge_bars = load_edge_bars(codes) if args.edge_score else {}

    candidates = {}
    publish_dt = datetime.now(KST)
    built_counts = {}
    edge_scored, edge_total = 0, 0
    for key in ("close", "swing", "daytrading"):
        payload = payloads.get(key, {})
        universe = load_universe(key, [payload.get("date"), publish_dt.date().isoformat()])
        mode = args.swing_score_mode if key == "swing" else "native"
        items = (build_items(key, payload, prev_closes, publish_dt, universe, mode)
                 if key in payloads else [])
        if key == "daytrading" and items:
            # 추격 금지 게이트 입력(2026-12-03): 당일 고가·시가. 장전 발행에는 분봉이 없어
            # 빈 dict 가 되고, 그때는 게이트가 fail-open(기존 동작)으로 남는다.
            extremes = load_today_extremes([it["stock_code"] for it in items])
            for it in items:
                hi, opn = extremes.get(it["stock_code"], (None, None))
                if hi:
                    it["day_high"] = str(int(round(hi)))
                if opn:
                    it["day_open"] = str(int(round(opn)))
        built_counts[key] = len(items)
        if universe:
            ranked = sum(1 for item in items if item.get("rank_pct") is not None)
            logger.info("[%s] rank_pct 부여 %d/%d건 (universe_size=%d, score_mode=%s)",
                        key, ranked, len(items), len(universe), mode)



        if items:
            source_date = _signal_date(payloads.get(key, {}).get("date"))
            ages = []
            for it in items:
                sd = _signal_date(it.get("signal_date"), source_date)
                if sd is not None:
                    ages.append((publish_dt.date() - sd).days)
            if ages:
                logger.info("[%s] signal_date %d~%d일 전 (발행일 %s, valid_until예: %s)",
                            key, min(ages), max(ages), publish_dt.date(),
                            items[0].get("valid_until"))
                if max(ages) > 3:
                    logger.warning(
                        "[%s] 종목별 신호가 최대 %d일 전 — 소비자(루프)의 후보별 신선도 "
                        "게이트가 이 후보를 차단한다. 스크리너가 signal_date 를 갱신하지 "
                        "않는지 확인할 것.", key, max(ages))



        if items:
            items.sort(key=lambda i: i["score"], reverse=True)
            items = items[: args.max_items]



        if items and not args.allow_degenerate_scores:
            scores = [i["score"] for i in items]
            modal = max(set(scores), key=scores.count)
            same = sum(1 for s in scores if s == modal)
            if len(items) >= 5 and same / len(items) >= args.degenerate_ratio:
                kept = [i for i in items if i["score"] != modal]
                logger.warning(
                    "[%s] 점수 퇴화 — %d/%d건이 동일값 %.2f → 그 항목만 제외하고 %d건 발행",
                    key, same, len(items), modal, len(kept))
                items = kept



        if key == "swing" and items and args.min_swing_confidence > 0:
            thr = args.min_swing_confidence
            kept = [i for i in items
                    if i.get("confidence") is None or float(i["confidence"]) >= thr]
            dropped = len(items) - len(kept)
            if dropped:
                logger.info("[swing] confidence < %.2f 후보 %d건 제외 (매수 대상 아님)",
                            thr, dropped)
            items = kept
        if items and not args.allow_degenerate_scores and len(items) < args.min_items:
            logger.warning(
                "[%s] 유효 후보 %d건(< 최소 %d건) → 이 전략은 빈 리스트로 발행",
                key, len(items), args.min_items)
            items = []

        if args.edge_score and items:
            attach_edge_scores(items, edge_bars)
        candidates[key] = {"items": items}

    feed = {
        "generated_at": publish_dt.isoformat(timespec="seconds"),
        "source": "analyist_dd",
        "candidates": candidates,
    }



    regime = _load_regime()
    if regime:
        feed["regime"] = regime



    try:
        with open("/home/jhshi/analyist_dd/data/state/us_overnight.json", encoding="utf-8") as fh:
            us_ctx = json.load(fh)
        feed["us_overnight"] = us_ctx
    except Exception:
        pass


    try:
        with open("/home/jhshi/analyist_dd/data/state/market_probability.json",
                  encoding="utf-8") as fh:
            feed["market_probability"] = json.load(fh)
    except Exception:
        pass
    stats = None if args.no_stats else load_stats()
    if stats:
        feed["scoring_summary"] = {"screener_stats": stats}




    if not args.dry_run:
        src_total = sum(len(p.get("candidates") or p.get("items") or [])
                        for p in payloads.values())
        claimed_total = sum(built_counts.values())
        persisted_total = sum(len(b["items"]) for b in candidates.values())
        if src_total or claimed_total:
            _record_feed_claim(src_total, claimed_total, persisted_total,
                               note="close=%d swing=%d daytrading=%d edge_scored=%d/%d"
                                    % (built_counts.get("close", 0),
                                       built_counts.get("swing", 0),
                                       built_counts.get("daytrading", 0),
                                       edge_scored, edge_total))


    ok = True
    for key, block in candidates.items():
        items = block["items"]
        scores = [i["score"] for i in items]
        if scores:
            scores_sorted = sorted(scores)
            median = scores_sorted[len(scores_sorted) // 2]
            spread = round(max(scores) - min(scores), 2)
            logger.info("[%s] %d건 | score min=%.1f median=%.1f max=%.1f spread=%.1f",
                        key, len(items), min(scores), median, max(scores), spread)
            if spread < 5:
                logger.warning("[%s] 점수 분포가 좁다(spread %.1f) — 문턱 선별이 무의미할 수 있음",
                               key, spread)
        else:
            logger.info("[%s] 후보 0건", key)
        if args.edge_score:
            scored = sum(1 for i in items if i.get("edge_score") is not None)
            edge_scored += scored
            edge_total += len(items)
            if items:
                logger.info("[%s] edge_scored=%d/%d", key, scored, len(items))




    if args.edge_score:
        feed["edge_scored"] = "%d/%d" % (edge_scored, edge_total)

    edge_summary = ("edge_scored=%d/%d" % (edge_scored, edge_total)) if args.edge_score else ""
    text = json.dumps(feed, ensure_ascii=False, indent=1)
    if args.dry_run:
        print(text)
        logger.info("dry-run — 파일 쓰기 생략 (%s) %s", args.output, edge_summary)
        return 0 if ok else 1

    os.makedirs(os.path.dirname(args.output), exist_ok=True)
    tmp = args.output + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
    os.replace(tmp, args.output)
    logger.info("발행 완료: %s (%d bytes, generated_at=%s) %s",
                args.output, len(text.encode("utf-8")), feed["generated_at"], edge_summary)
    return 0


if __name__ == "__main__":
    sys.exit(main())
