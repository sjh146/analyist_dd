#!/usr/bin/env python3
"""단타 스캘핑 경로 불변식 감사(읽기 전용).

시장 중 5분마다 돌아 '의도대로 매매되는가'를 수치로 남긴다. 코드는 건드리지 않는다.
산출: reports/scalp_audit_latest.json, reports/scalp_findings.jsonl(지문 중복 제거)
종료코드: 0 정상 / 1 위반 있음 / 2 판정 불가
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import urllib.request
from datetime import datetime, timezone, timedelta

KST = timezone(timedelta(hours=9))
LOGGER = logging.getLogger("scalp_audit")
REPO = "/home/jhshi/analyist_dd"
TRADER = r"C:\Users\jhshi\trader-agent"
BRIDGE = "http://127.0.0.1:8100"
FEED = "http://127.0.0.1:8090/screener_latest.json"
OUT_JSON = os.path.join(REPO, "reports", "scalp_audit_latest.json")
OUT_JSONL = os.path.join(REPO, "reports", "scalp_findings.jsonl")
MIN_LIQUIDITY = 5_000_000_000
STALE_ORDER_S = 90.0
MISMATCH_TOLERANCE_PCT = 0.3
SYNC_DEADLINE_MINUTE = 15 * 60 + 50


def _get(url: str, timeout: float = 8.0):
    req = urllib.request.Request(url, headers={"User-Agent": "scalp-audit"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _journal_copy() -> sqlite3.Connection | None:
    src = os.path.join("/mnt/c/Users/jhshi/trader-agent/journal", "trade_journal.sqlite3")
    if not os.path.exists(src):
        return None
    tmpdir = tempfile.mkdtemp(prefix="journal_")
    dst = os.path.join(tmpdir, "j.sqlite3")
    try:
        for suffix in ("", "-wal", "-shm"):
            if os.path.exists(src + suffix):
                shutil.copy2(src + suffix, dst + suffix)
        return sqlite3.connect(dst)
    except Exception as exc:
        LOGGER.warning("journal copy failed: %s", exc)
        return None


def _open_trades(conn: sqlite3.Connection) -> list[dict]:
    cols = [r[1] for r in conn.execute("PRAGMA table_info(trades)")]
    rows = conn.execute(
        "SELECT code, screener, qty, price, stop_pct, tp_pct, hwm_price, ts "
        "FROM trades WHERE exit_price IS NULL OR exit_ts IS NULL"
    ).fetchall()
    out = []
    for row in rows:
        d = dict(zip(["code", "screener", "qty", "price", "stop_pct", "tp_pct",
                      "hwm_price", "ts"], row))
        out.append(d)
    return out


def _today_entries(conn: sqlite3.Connection) -> list[dict]:
    rows = conn.execute(
        "SELECT code, screener, qty, price, ts, exit_price FROM trades "
        "WHERE date(ts) = date('now','+9 hours') ORDER BY id"
    ).fetchall()
    return [{"code": r[0], "screener": r[1], "qty": r[2], "price": r[3],
             "ts": r[4], "exit_price": r[5]} for r in rows]


def _today_closes(conn: sqlite3.Connection, today: str) -> list[dict]:
    tomorrow = (datetime.fromisoformat(today) + timedelta(days=1)).date().isoformat()
    cols = {r[1] for r in conn.execute("PRAGMA table_info(trades)")}
    algo_col = "algo_json" if "algo_json" in cols else "NULL"
    rows = conn.execute(
        "SELECT code, screener, qty, price, exit_price, ts, exit_ts, exit_reason, "
        + algo_col + " FROM trades "
        "WHERE exit_price IS NOT NULL AND exit_price > 0 "
        "AND exit_ts >= ? AND exit_ts < ? ORDER BY id",
        (today + "T00:00:00", tomorrow + "T00:00:00"),
    ).fetchall()
    out = []
    for r in rows:
        algo: dict = {}
        if r[8]:
            try:
                parsed = json.loads(r[8])
            except (TypeError, ValueError) as exc:
                LOGGER.warning("close row %s algo_json unparseable: %s", r[0], exc)
                parsed = None
            if isinstance(parsed, dict):
                algo = parsed
        out.append({"code": r[0], "screener": r[1], "qty": r[2], "price": r[3],
                    "exit_price": r[4], "ts": r[5], "exit_ts": r[6], "exit_reason": r[7],
                    "algo": algo})
    return out


def price_is_a_quote(row: dict) -> bool:
    """청산가가 체결가가 아니라 주문 시점 호가인지 판별한다.

    시장가 청산(`execute`)은 브로커 에코가 0 이라 저널에 참조호가를 적는다.
    지정가 우선 청산도 미체결 폴백을 타면 같은 경로로 시장가가 되므로 같은 표식을 남긴다.
    """
    algo = row.get("algo") or {}
    if str(algo.get("fallback") or "") == "market_after_limit":
        return True
    return str(algo.get("exit_order") or "") == "market"


def classify_close_gap(row: dict, avg_sell: float, now: datetime) -> dict | None:
    """저널 청산가와 브로커 평균매도가의 차이를 '결함'과 '측정값'으로 나눈다.

    시장가 청산의 저널가는 호가다. 장 마감 후 15:45 정정 배치(trader-journal-sync)가
    브로커 평균매도로 덮어쓰기 전까지의 차이는 슬리피지 측정값이지 원장 결함이 아니다.
    반대로 정정 배치가 지난 뒤에도 남은 차이는 정정 실패 또는 지정가 체결가 불일치다.
    """
    jp = float(row["exit_price"] or 0)
    if jp <= 0:
        return None
    gap = (avg_sell - jp) / jp * 100.0
    if abs(gap) < MISMATCH_TOLERANCE_PCT:
        return None
    detail = "{0} 저널청산 {1:,.0f} vs 브로커평균매도 {2:,.0f} ({3:+.2f}%)".format(
        row["code"], jp, avg_sell, gap)
    local = now.replace(tzinfo=KST) if now.tzinfo is None else now.astimezone(KST)
    if local.hour * 60 + local.minute < SYNC_DEADLINE_MINUTE:
        source = "시장가 호가" if price_is_a_quote(row) else "지정가 주문가"
        return {"kind": "exit_slippage_pre_sync", "severity": "info",
                "detail": detail + " — {0} vs 체결가(정정 배치 15:45 이전)".format(source)}
    return {"kind": "journal_fill_mismatch", "severity": "high",
            "detail": detail + " — 15:45 정정 후 잔존(정정 배치 실패 의심)"}


def _num0(value) -> float:
    try:
        return float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return 0.0


def _fingerprint(kind: str, detail: str) -> str:
    return hashlib.sha256((kind + "|" + detail).encode("utf-8")).hexdigest()[:16]


def _seen(path: str) -> set:
    seen = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for lineno, line in enumerate(fh, 1):
                try:
                    seen.add(json.loads(line).get("fp"))
                except ValueError as exc:
                    LOGGER.warning("%s:%s unparseable findings line skipped: %s",
                                   path, lineno, exc)
    return seen


def parse_exit_blocks(lines: list[str]) -> dict:
    """runner.log 줄들에서 'exit failed <code>' 반복을 센다."""
    blocked: dict = {}
    for line in lines:
        if "exit failed" not in line:
            continue
        parts = line.split("exit failed", 1)[1].strip().split()
        if not parts:
            continue
        code = parts[0].rstrip(":")
        blocked[code] = blocked.get(code, 0) + 1
    return {c: n for c, n in blocked.items() if n >= 3}


def halt_with_positions(loop_state: dict, positions: list) -> str:
    """halt 상태에서 포지션을 들고 있으면 사유 문자열, 아니면 빈 문자열."""
    if not (loop_state.get("loop") or {}).get("halt"):
        return ""
    if not positions:
        return ""
    codes = ",".join(str(p.get("code")) for p in positions[:4])
    reason = str((loop_state.get("loop") or {}).get("halt_reason"))[:60]
    return "halt 중인데 보유 {0}건({1}) — 청산이 멈출 수 있음: {2}".format(len(positions), codes, reason)


def audit() -> dict:
    now = datetime.now(KST)
    findings: list[dict] = []
    state: dict = {"at": now.isoformat(timespec="seconds")}

    def add(kind, detail, severity="high"):
        findings.append({"kind": kind, "detail": detail, "severity": severity,
                         "fp": _fingerprint(kind, detail)})

    try:
        state["bridge"] = _get(BRIDGE + "/health")
    except Exception as exc:
        add("bridge_down", str(exc)[:120])
        state["bridge"] = {"ok": False}

    positions, orders, quotes = [], [], {}
    positions_known = False
    orders_known = False
    if state.get("bridge", {}).get("ok"):
        try:
            positions = _get(BRIDGE + "/positions").get("positions", []) or []
            positions_known = True
        except Exception as exc:
            add("positions_unreadable", str(exc)[:120])
        try:
            orders = _get(BRIDGE + "/orders").get("orders", []) or []
            orders_known = True
        except Exception as exc:
            add("orders_unreadable", str(exc)[:120])
        codes = [str(p.get("code")) for p in positions if p.get("code")]
        if codes:
            try:
                quotes = _get(BRIDGE + "/quotes?codes=" + ",".join(codes)).get("quotes", {}) or {}
            except Exception as exc:
                add("quotes_unreadable", str(exc)[:120])

    loop_state_path = "/mnt/c/Users/jhshi/trader-agent/loop_state.json"
    if positions_known and positions:
        try:
            with open(loop_state_path, encoding="utf-8") as fh:
                loop_state = json.load(fh)
            detail = halt_with_positions(loop_state, positions)
            if detail:
                add("halt_with_position", detail, severity="critical")
        except Exception as exc:
            LOGGER.warning("halt-with-position check skipped: loop_state unreadable: %s", exc)

    runner_log = "/mnt/c/Users/jhshi/trader-agent/runner.log"
    try:
        with open(runner_log, encoding="utf-8", errors="replace") as fh:
            tail_lines = fh.readlines()[-400:]
        heavy = parse_exit_blocks(tail_lines)
        if heavy:
            worst = max(heavy.items(), key=lambda kv: kv[1])
            add("exit_blocked_repeat",
                "청산 실패 반복: {0} (최근 400줄) — {1} {2}회".format(
                    ", ".join("{0}:{1}".format(c, n) for c, n in sorted(heavy.items())[:4]),
                    worst[0], worst[1]))
    except Exception as exc:
        LOGGER.warning("exit-block check skipped: runner.log unreadable: %s", exc)

    try:
        feed = _get(FEED)
        state["feed_generated_at"] = feed.get("generated_at")
        items = (feed.get("candidates", {}).get("daytrading", {}) or {}).get("items") or []
        state["daytrading_items"] = len(items)
        have_tv = [x for x in items if x.get("trading_value") is not None]
        if items and not have_tv:
            add("feed_missing_trading_value", "daytrading {0}건 전부 trading_value 없음".format(len(items)),
                severity="medium")
        thin = [x["stock_code"] for x in have_tv
                if (x.get("trading_value") or 0) < MIN_LIQUIDITY]
        if thin:
            add("thin_liquidity_candidate",
                "{0}건 < {1:,.0f}원: {2}".format(len(thin), MIN_LIQUIDITY, ",".join(thin[:8])))
    except Exception as exc:
        add("feed_unreadable", str(exc)[:120])

    broker_realized = {}
    try:
        pnl = _get(BRIDGE + "/daily_pnl").get("daily_pnl", {}) or {}
        for it in pnl.get("items") or []:
            code = str(it.get("code") or "")
            sell_qty = int(_num0(it.get("sell_qty")))
            avg_sell = _num0(it.get("avg_sell_price"))
            avg_buy = _num0(it.get("avg_buy_price"))
            if code and sell_qty > 0:
                broker_realized[code] = {"qty": sell_qty, "avg_sell": avg_sell,
                                         "avg_buy": avg_buy}
        state["broker_realized_codes"] = len(broker_realized)
    except Exception as exc:
        add("daily_pnl_unreadable", str(exc)[:120], severity="medium")

    conn = _journal_copy()
    journal_open, today, closes = [], [], []
    if conn is None:
        add("journal_unreadable", "trade_journal.sqlite3 복사 실패")
    else:
        try:
            journal_open = _open_trades(conn)
            today = _today_entries(conn)
            closes = _today_closes(conn, now.date().isoformat())
        finally:
            conn.close()

    broker_codes = {str(p.get("code")) for p in positions if p.get("code")}
    journal_codes = {str(r["code"]) for r in journal_open}
    pending_codes = {str(o.get("code")) for o in orders
                     if str(o.get("code")) and int(o.get("filled_qty") or 0) == 0}
    if positions_known and orders_known:
        for code in sorted(broker_codes - journal_codes):
            add("broker_without_journal", code)
        for code in sorted(journal_codes - broker_codes - pending_codes):
            add("journal_without_broker", code)
        state["reconcile"] = "checked"
    elif positions_known:
        for code in sorted(broker_codes - journal_codes):
            add("broker_without_journal", code)
        missing = sorted(journal_codes - broker_codes)
        if missing:
            add("journal_side_unverified",
                "미체결 주문 목록 판정 불가 — 저널 보유 {0}건의 브로커 부재를 단정하지 않음: {1}".format(
                    len(missing), ",".join(missing[:8])), severity="medium")
        state["reconcile"] = "positions checked, orders unverified"
    else:
        state["reconcile"] = "unverified: broker positions unreadable"
    state["positions_known"] = positions_known

    for row in journal_open:
        code = str(row["code"])
        q = quotes.get(code) or {}
        cur = q.get("current") or q.get("price")
        entry = float(row["price"] or 0)
        stop = float(row["stop_pct"] or 0)
        if not cur or not entry or stop <= 0:
            continue
        line = entry * (1.0 - stop)
        if float(cur) <= line:
            add("stop_not_fired",
                "{0} 현재 {1:,.0f} <= 손절 {2:,.0f} (진입 {3:,.0f}, {4:.2%})".format(
                    code, float(cur), line, entry, stop))

    for row in today:
        if row["screener"] != "daytrading" or row["exit_price"] is not None:
            continue
        if row["qty"] == 0:
            add("zero_qty_entry", str(row["code"]))
        if row["price"] and row["price"] <= 0:
            add("bad_entry_price", "{0} {1}".format(row["code"], row["price"]))

    for row in closes:
        code = str(row["code"])
        if row["exit_price"] is None or code not in broker_realized:
            continue
        if "cancelled unfilled" in str(row.get("exit_reason") or ""):
            continue
        avg_sell = broker_realized[code]["avg_sell"]
        if not avg_sell:
            continue
        gap_verdict = classify_close_gap(row, avg_sell, now)
        if gap_verdict:
            add(gap_verdict["kind"], gap_verdict["detail"],
                severity=gap_verdict["severity"])

    for order in orders:
        code = str(order.get("code"))
        fy = int(order.get("filled_qty") or 0)
        if fy == 0:
            add("unfilled_order_open",
                "{0} 주문 {1} 미체결 (취소가능 {2})".format(code, order.get("order_no"),
                                                         order.get("cancelable_qty")),
                severity="medium")

    state["positions"] = [{"code": p.get("code"), "qty": p.get("qty"),
                           "eval_pnl": p.get("eval_pnl")} for p in positions]
    state["orders_known"] = orders_known
    state["open_orders"] = len(orders) if orders_known else None
    state["pending_entry_codes"] = (sorted(journal_codes & pending_codes)
                                    if orders_known else None)
    state["journal_open"] = len(journal_open)
    state["findings"] = findings
    alerts = [f for f in findings if f.get("severity") != "info"]
    state["alerts"] = len(alerts)
    state["verdict"] = "OK" if not alerts else "ALERT:" + ",".join(
        sorted({f["kind"] for f in alerts}))
    return state


def summary_line(state: dict) -> str:
    """한 줄 요약. 포지션 '판정 불가'를 0(플랫)으로 표시하지 않는다.

    WHY(2026-12-04 실측): 브리지가 내려간 10:05 감사에서 요약 줄이 `pos 0` 을 인쇄했다.
    응답을 못 읽은 상태(positions_known=False)를 0주 보유로 읽으면, 사람이 크론 출력만 보고
    '보유 없음'으로 오독한다 — JSON 에는 unverified 로 남아 있었다.
    """
    positions_known = bool(state.get("positions_known"))
    pos = len(state.get("positions", []) or []) if positions_known else "unverified"
    notes = [f for f in state.get("findings", []) if f.get("severity") == "info"]
    journal_open = state.get("journal_open")
    return "{0} {1} | pos {2} | journal_open {3} | slippage {4} | new findings {5}".format(
        state.get("at"),
        state.get("verdict"),
        pos,
        "-" if journal_open is None else journal_open,
        len(notes),
        int(state.get("new_findings", 0) or 0),
    )


def main() -> int:
    state = audit()
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)
    seen = _seen(OUT_JSONL)
    new_rows = [f for f in state["findings"] if f["fp"] not in seen]
    if new_rows:
        with open(OUT_JSONL, "a", encoding="utf-8") as fh:
            for row in new_rows:
                row["at"] = state["at"]
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    notes = [f for f in state["findings"] if f.get("severity") == "info"]
    state["new_findings"] = len(new_rows)
    print(summary_line(state))
    for note in notes:
        print("  info:", note["detail"])
    if not state.get("bridge", {}).get("ok"):
        return 2
    return 1 if state.get("alerts") else 0


if __name__ == "__main__":
    sys.exit(main())
