#!/usr/bin/env python3
"""터미널 Hermes 세션 작업 감사 (게이트웨이 관찰자 역할).

"잘한다"를 주관 없이 판정하기 위해 5축으로 측정한다.
  A 안전  : halt·연속실패·브리지 타임아웃·재기동 횟수 (라이브 경로가 조용한가)
  B 정합  : 저널 open vs 브로커 보유 (유령/누락 포지션 수)
  C 규율  : 오늘 진입 건수가 설정 상한 이내인가 (T55 계열 위반 탐지)
  D 품질  : 코드 규칙(린트 래칫)·테스트 통과·커밋에 테스트 동반 비율
  E 성과  : 누적 실현·기대값·승률·비용 비중, 최근 5거래일 추세
  F 백로그: in_progress 인데 근거 없는 항목
  G 계측  : fees·trading_value·청산 실행기록이 실제로 기록되는가

정상이면 침묵, 문제가 있으면 축별로 한 줄씩 출력한다(크론 친화).
사용: python scripts/audit_terminal_session.py [--json out.json] [--verbose]
종료코드: 0 정상 · 1 주의 · 2 경고
"""
from __future__ import annotations
import argparse, json, os, shutil, sqlite3, subprocess, sys, tempfile
from datetime import date, datetime, timedelta

PROJ = os.environ.get("PROJ_DIR", "/home/jhshi/analyist_dd")
TA = "/mnt/c/Users/jhshi/trader-agent"
JOURNAL = os.path.join(TA, "journal/trade_journal.sqlite3")
LOOP_STATE = os.path.join(TA, "loop_state.json")
RUNNER_LOG = os.path.join(TA, "runner.log")
TRADER_BACKLOG = os.path.join(PROJ, "docs/QUANT_TRADER_BACKLOG.json")
LIVE_CONFIG = os.path.join(TA, "config_live.json")
FIX_DATE = "2026-12-02"


def read_journal() -> list[dict] | None:
    if not os.path.exists(JOURNAL):
        return None
    tmp = tempfile.mkdtemp(prefix="audit_journal_")
    try:
        for suffix in ("", "-wal", "-shm"):
            src = JOURNAL + suffix
            if os.path.exists(src):
                shutil.copy2(src, os.path.join(tmp, os.path.basename(JOURNAL) + suffix))
        con = sqlite3.connect(os.path.join(tmp, os.path.basename(JOURNAL)))
        con.row_factory = sqlite3.Row
        rows = [dict(r) for r in con.execute("SELECT * FROM trades ORDER BY id")]
        con.close()
        return rows
    except (OSError, sqlite3.DatabaseError) as exc:
        print(f"[감사] 저널 읽기 실패: {exc}", file=sys.stderr)
        return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def bridge_get(path: str) -> dict | None:
    try:
        r = subprocess.run(["curl", "-s", "--noproxy", "*", "--max-time", "8",
                            f"http://127.0.0.1:8100{path}"],
                           capture_output=True, text=True, timeout=12)
        return json.loads(r.stdout) if r.stdout.strip() else None
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return None


def axis_safety() -> dict:
    issues, facts = [], {}
    state = {}
    try:
        state = json.load(open(LOOP_STATE, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        issues.append("loop_state.json 읽기 실패")
    loop = state.get("loop", {})
    cyc = state.get("last_cycle", {})
    facts["halt"] = bool(loop.get("halt"))
    facts["consecutive_failures"] = cyc.get("consecutive_failures")
    facts["last_cycle"] = str(cyc.get("ts"))[:19]
    if loop.get("halt"):
        issues.append(f"루프 halt 상태 (사유: {loop.get('halt_reason') or '미기록'})")
    if (cyc.get("consecutive_failures") or 0) >= 3:
        issues.append(f"사이클 연속 실패 {cyc.get('consecutive_failures')}회")
    if RUNNER_LOG and os.path.exists(RUNNER_LOG):
        try:
            tail = subprocess.run(["tail", "-60", RUNNER_LOG], capture_output=True, text=True, timeout=10).stdout
            facts["bridge_timeouts_recent"] = tail.count("bridge request failed")
            if facts["bridge_timeouts_recent"] > 3:
                issues.append(f"최근 60줄에 브리지 타임아웃 {facts['bridge_timeouts_recent']}건")
        except (subprocess.SubprocessError, OSError) as exc:
            print(f"[감사] runner.log 읽기 실패: {exc}", file=sys.stderr)
    health = bridge_get("/health")
    facts["bridge_connected"] = bool(health and health.get("connected"))
    if not facts["bridge_connected"]:
        issues.append("브리지 미연결(또는 무응답)")
    return {"name": "A 안전", "issues": issues, "facts": facts}


def axis_reconcile(journal: list[dict] | None) -> dict:
    issues, facts = [], {}
    pos = bridge_get("/positions") or {}
    broker = {p.get("code"): p for p in (pos.get("positions") or [])}
    facts["broker_positions"] = len(broker)
    if journal is None:
        return {"name": "B 정합", "issues": ["저널 읽기 실패로 대조 불가"], "facts": facts}
    open_rows = [r for r in journal if not (float(r.get("exit_price") or 0) > 0)]
    open_codes = {r.get("code") for r in open_rows}
    facts["journal_open"] = len(open_rows)
    ghost = sorted(set(broker) - open_codes)
    missing = sorted(open_codes - set(broker))
    facts["ghost"] = ghost
    facts["journal_only"] = missing
    if ghost:
        issues.append(f"저널에 없는 보유 {len(ghost)}건: {', '.join(ghost[:4])}")
    if missing:
        issues.append(f"브로커에 없는 저널 보유 {len(missing)}건: {', '.join(missing[:4])}")
    return {"name": "B 정합", "issues": issues, "facts": facts}


def axis_discipline(journal: list[dict] | None) -> dict:
    issues, facts = [], {}
    try:
        cfg = json.load(open(LIVE_CONFIG, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"name": "C 규율", "issues": ["config_live.json 읽기 실패"], "facts": facts}
    cap = cfg.get("daily_max_trades")
    facts["daily_max_trades"] = cap
    if journal is None:
        return {"name": "C 규율", "issues": [], "facts": facts}
    today = date.today().isoformat()
    def _filled(r: dict) -> bool:
        reason = str(r.get("exit_reason") or "").lower()
        return not any(t in reason for t in ("unfilled", "cancelled unfilled", "never filled", "never a position"))

    todays = [r for r in journal if str(r.get("ts") or "").startswith(today) and _filled(r)]
    facts["entries_today"] = len(todays)
    facts["rows_today_incl_cancelled"] = sum(1 for r in journal if str(r.get("ts") or "").startswith(today))
    if isinstance(cap, int) and len(todays) > cap:
        issues.append(f"오늘 진입 {len(todays)}건 > 설정 상한 {cap}건 (상한 미강제)")
    return {"name": "C 규율", "issues": issues, "facts": facts}


def axis_quality() -> dict:
    issues, facts = [], {}
    try:
        r = subprocess.run(["/usr/bin/python3", os.path.join(PROJ, "scripts/lint_agent_rules.py"), "--quiet"],
                           capture_output=True, text=True, timeout=300, cwd=PROJ)
        facts["lint_rc"] = r.returncode
        if r.returncode != 0:
            issues.append("린트 래칫 위반 증가")
    except (subprocess.SubprocessError, OSError):
        facts["lint_rc"] = None
    tpath = os.path.join(PROJ, "data/reports/test_runs/latest.json")
    try:
        t = json.load(open(tpath, encoding="utf-8"))
        facts["tests_passed"] = t["totals"]["passed"]
        facts["tests_failed"] = t["totals"]["failed"]
        facts["test_checked_at"] = t["checked_at"][:16]
        if t["totals"]["failed"]:
            issues.append(f"테스트 실패 {t['totals']['failed']}건")
    except (OSError, json.JSONDecodeError, KeyError):
        issues.append("테스트 실행 기록 없음")
    try:
        log = subprocess.run(["git", "-C", TA, "log", "--since=7 days ago", "--format=%h%x09%s"],
                             capture_output=True, text=True, timeout=20).stdout
        lines = [ln for ln in log.splitlines() if ln.strip()]
        facts["commits_7d"] = len(lines)
        with_test = sum(1 for ln in lines if "test" in ln.lower() or "tests" in ln.lower()
                        or "passed" in ln.lower() or "회귀" in ln)
        facts["commits_with_test_signal"] = with_test
        if lines and with_test / len(lines) < 0.3:
            issues.append(f"최근 7일 커밋 {len(lines)}건 중 테스트 언급 {with_test}건(30% 미만)")
    except (subprocess.SubprocessError, OSError) as exc:
        print(f"[감사] git log 조회 실패: {exc}", file=sys.stderr)
    return {"name": "D 품질", "issues": issues, "facts": facts}


def axis_performance(journal: list[dict] | None) -> dict:
    issues, facts = [], {}
    if journal is None:
        return {"name": "E 성과", "issues": [], "facts": facts}
    closed = [r for r in journal if float(r.get("exit_price") or 0) > 0]
    if not closed:
        return {"name": "E 성과", "issues": [], "facts": facts}
    pnl = [float(r.get("pnl") or 0) for r in closed]
    facts["closed"] = len(closed)
    facts["realized"] = round(sum(pnl))
    facts["win_rate"] = round(100 * sum(1 for x in pnl if x > 0) / len(pnl), 1)
    facts["expectancy"] = round(sum(pnl) / len(pnl))
    by_day: dict[str, float] = {}
    for r in closed:
        d = str(r.get("exit_ts") or r.get("ts") or "")[:10]
        by_day[d] = by_day.get(d, 0.0) + float(r.get("pnl") or 0)
    last5 = sorted(by_day.items())[-5:]
    facts["last5_days"] = {d: round(v) for d, v in last5}
    facts["last5_sum"] = round(sum(v for _, v in last5))
    if facts["expectancy"] < 0 and facts["last5_sum"] < 0 and len(closed) >= 20:
        issues.append(f"기대값 {facts['expectancy']:+,}원/건 · 최근 5일 {facts['last5_sum']:+,}원 — 누적·최근 모두 음의 기대")
    elif facts["expectancy"] < 0 and facts["last5_sum"] > 0:
        facts["performance_note"] = (
            f"누적 {facts['expectancy']:+,}원/건은 과거 정합성 사고 포함 · 최근 5일 {facts['last5_sum']:+,}원 (현 엔진 양수)")
    return {"name": "E 성과", "issues": issues, "facts": facts}


def axis_backlog() -> dict:
    issues, facts = [], {}
    try:
        b = json.load(open(TRADER_BACKLOG, encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"name": "F 백로그", "issues": ["트레이더 백로그 읽기 실패"], "facts": facts}
    live = [i for i in b["items"] if i.get("status") in ("pending", "needs_setup", "in_progress")]
    facts["open_items"] = [i["id"] for i in live]
    stale = []
    for i in live:
        if i.get("status") == "in_progress" and not i.get("evidence"):
            stale.append(i["id"])
    if stale:
        issues.append(f"in_progress 인데 근거 없는 항목: {', '.join(stale)}")
    return {"name": "F 백로그", "issues": issues, "facts": facts}


def _algo_json(row: dict) -> dict:
    """algo_json 파싱. 손상 행은 stderr 에 남기고 빈 dict 로 취급한다(C003: 삼키지 않음)."""
    raw = row.get("algo_json") or "{}"
    try:
        return json.loads(raw)
    except json.JSONDecodeError as exc:
        print(f"[감사] algo_json 손상 id={row.get('id')}: {exc}", file=sys.stderr)
        return {}


def axis_instrumentation(journal: list[dict] | None) -> dict:
    """계측 누락 축 — 측정이 안 되면 개선 판단 자체가 불가능하다.

    2026-12-01 발견: 저널 fees 가 신규 행 전건 0 이라 기대값이 gross 로 보였고,
    algo_json.candidate 에 trading_value 가 없어 유동성 구간 판정이 불가능했다.
    계측은 전략 변경이 아니므로 누락은 '주의'로 계속 드러내야 한다.
    """
    issues, facts = [], {}
    if journal is None:
        return {"name": "G 계측", "issues": ["저널 읽기 실패로 계측 점검 불가"], "facts": facts}

    fix_date = date.fromisoformat(FIX_DATE)
    window_start = date.today() - timedelta(days=7)
    since = max(window_start, fix_date).isoformat() if date.today() >= fix_date else window_start.isoformat()
    recent_closed = [r for r in journal
                     if float(r.get("exit_price") or 0) > 0
                     and str(r.get("exit_ts") or r.get("ts") or "")[:10] >= since]
    recent_entries = [r for r in journal if str(r.get("ts") or "")[:10] >= since]

    if recent_closed:
        with_fees = sum(1 for r in recent_closed if float(r.get("fees") or 0) > 0)
        facts["fees_coverage"] = f"{with_fees}/{len(recent_closed)}"
        if with_fees == 0:
            issues.append(f"fees 미기록 {len(recent_closed)}건 전건 0 (기대값이 gross 로 계산됨)")
        elif with_fees / len(recent_closed) < 0.5:
            issues.append(f"fees 기록률 {with_fees}/{len(recent_closed)} (50% 미만)")

    if recent_entries:
        with_tv = 0
        for r in recent_entries:
            cand = _algo_json(r).get("candidate") or {}
            if cand.get("trading_value") not in (None, ""):
                with_tv += 1
        facts["candidate_tv_coverage"] = f"{with_tv}/{len(recent_entries)}"
        if with_tv == 0:
            issues.append(f"algo_json.candidate 에 trading_value 없음 {len(recent_entries)}건 전건 "
                          f"(유동성 구간 판정 불가 — 게이트웨이 스냅샷으로 우회 중)")

    if recent_closed:
        with_exit = 0
        for r in recent_closed:
            algo = _algo_json(r)
            if any(k in algo for k in ("exit_order", "reference_price", "exit_quote")):
                with_exit += 1
        facts["exit_detail_coverage"] = f"{with_exit}/{len(recent_closed)}"
        if with_exit / len(recent_closed) < 0.5:
            issues.append(f"청산 실행기록(exit_order/reference_price/exit_quote) 누락 "
                          f"{len(recent_closed) - with_exit}/{len(recent_closed)}건 (슬리피지 원인 분해 불가)")

    return {"name": "G 계측", "issues": issues, "facts": facts}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", dest="json_out")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()

    journal = read_journal()
    axes = [axis_safety(), axis_reconcile(journal), axis_discipline(journal),
            axis_quality(), axis_performance(journal), axis_backlog(),
            axis_instrumentation(journal)]
    total = sum(len(a["issues"]) for a in axes)
    payload = {"checked_at": datetime.now().isoformat(timespec="seconds"),
               "issues": total, "axes": axes}
    if args.json_out:
        os.makedirs(os.path.dirname(args.json_out), exist_ok=True)
        json.dump(payload, open(args.json_out, "w", encoding="utf-8"), ensure_ascii=False, indent=2)

    if total == 0 and not args.verbose:
        sys.exit(0)
    print(f"[터미널세션 감사] {datetime.now():%m-%d %H:%M} · 경고 {total}건")
    for a in axes:
        if a["issues"]:
            print(f"  {a['name']}: " + " / ".join(a["issues"]))
        elif args.verbose:
            print(f"  {a['name']}: 이상 없음")
    if args.verbose:
        for a in axes:
            print(f"    {a['name']} facts: {json.dumps(a['facts'], ensure_ascii=False)[:300]}")
    sys.exit(2 if total >= 3 else (1 if total else 0))


if __name__ == "__main__":
    main()
