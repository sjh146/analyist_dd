#!/usr/bin/env python3
"""매매 규칙 통계 판정 프로토콜 — docs/RULE_PROTOCOL.json 에 규칙별 판정 상태를 남긴다.

WHY (2026-12-02 실측): 라이브 표본은 작고 분산이 크다(전량 표본 n=57, ret% sd 4.63% ≫ 평균
-0.98%). "규칙이 개선됐다/아니다"를 감으로 판정하면 잡음에 휘둘린다. 이 스크립트는 규칙 단위로
① 최소 표본(min_n) ② 목표 수익률(target)을 등록하고, net_expectancy 리포트의 실측 통계로
3분기(insufficient/accept/reject)를 기계 판정한다.

판정 규칙: n < min_n → "insufficient" · ret% > target → "accept" · 그 외 → "reject"
단위 환산: metric net_per_trade(원) → ret% = net_per_trade / mean_notional × 100
(target 은 수익률 % 단위로 비교 — 2026-12-02 스펙. target 과 같은 값은 미달 취급=reject)

실측 근거 (2026-12-02, 저널 사본 조회 — open_copy 패턴, WSL /mnt/c 직접 open 불가):
  SELECT * FROM trades WHERE CAST(COALESCE(exit_price,0) AS REAL) > 0 ORDER BY ts
  → 전량 n=57(19일, 3.0건/일): ret% 평균 -0.9748, sd 4.6286, t=-1.59, 95%CI [-2.18, +0.23]
  → +0.2% 목표를 80% 검정력으로 검출하려면 4,200건(1,400일) 필요 — 감 판정 불가의 실측 근거
  → mean_notional 49,956원 · stop_pct 분포 0.01×22 / 0.0075×17 / 0.07×15 / NULL×3

사용:
  /usr/bin/python3 scripts/rule_protocol.py register --id R001 --hypothesis "..." \
      --metric net_per_trade --target 0.2 --min-n 100
  /usr/bin/python3 scripts/rule_protocol.py list
  /usr/bin/python3 scripts/rule_protocol.py status R001
  /usr/bin/python3 scripts/rule_protocol.py judge R001 [--data data/reports/net_expectancy.json]

멱등성: 같은 id 재등록은 거부(exit 1, 중복 행 없음). judge 는 기존 항목의
status/decided_at/evidence 만 갱신하고 재실행해도 항목 수가 늘지 않는다.
저장은 임시 파일 + os.replace 원자 교체. 자기신고(소스 수신/파서 생성/실제 저장 3분리)는
dq_claim.record_claim 을 재사용하며 실패해도 판정을 깨지 않는다(stderr 로그만).
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from datetime import datetime

import dq_claim

HERE = os.path.dirname(os.path.abspath(__file__))
PROJ = os.path.dirname(HERE)
DEFAULT_STORE = os.path.join(PROJ, "docs", "RULE_PROTOCOL.json")
DEFAULT_REPORT = os.path.join(PROJ, "data", "reports", "net_expectancy.json")
SUPPORTED_METRIC = "net_per_trade"

LOG = logging.getLogger("rule_protocol")


def store_path() -> str:
    return os.environ.get("RULE_PROTOCOL_PATH") or DEFAULT_STORE


def load_store(path: str) -> dict:
    """저장소 로드. 파일 없으면 빈 저장소. 형식 오류는 명시적 예외(삼키지 않는다)."""
    if not os.path.exists(path):
        return {"items": []}
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as exc:
        raise ValueError("저장소를 읽을 수 없다: %s (%s: %s)" % (path, type(exc).__name__, exc)) from exc
    if not isinstance(data, dict) or not isinstance(data.get("items"), list):
        raise ValueError("저장소 형식 오류: %s (items 배열 필요)" % path)
    return data


def save_store(path: str, store: dict) -> None:
    """임시 파일 + os.replace 로 원자 교체(재실행/크래시 안전)."""
    d = os.path.dirname(path)
    if d:
        os.makedirs(d, exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=2)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def register(store_path_arg: str, rule_id: str, hypothesis: str, metric: str,
             target: float, min_n: int) -> dict:
    """규칙 등록. 같은 id 재등록은 거부(ValueError → exit 1)."""
    if not rule_id or not rule_id.strip():
        raise ValueError("id 는 비어 있을 수 없다")
    if metric != SUPPORTED_METRIC:
        raise ValueError("지원 metric 은 %s 뿐이다(입력: %s)" % (SUPPORTED_METRIC, metric))
    if target <= 0:
        raise ValueError("target 은 0 보다 커야 한다(입력: %s)" % target)
    if min_n < 1:
        raise ValueError("min_n 은 1 이상이어야 한다(입력: %s)" % min_n)
    store = load_store(store_path_arg)
    for item in store["items"]:
        if item.get("id") == rule_id:
            raise ValueError("이미 등록된 id 다: %s (재등록 거부)" % rule_id)
    item = {
        "id": rule_id,
        "hypothesis": hypothesis,
        "metric": metric,
        "target": float(target),
        "min_n": int(min_n),
        "registered_at": datetime.now().isoformat(timespec="seconds"),
        "status": "registered",
        "decided_at": None,
        "evidence": None,
    }
    store["items"].append(item)
    save_store(store_path_arg, store)
    return item


def judge_item(item: dict, evidence: dict) -> str:
    """3분기 판정(순수 함수). evidence 는 n, ret_pct(%) 를 포함해야 한다."""
    if evidence["n"] < item["min_n"]:
        return "insufficient"
    if evidence["ret_pct"] > item["target"]:
        return "accept"
    return "reject"


def evidence_from_report(report: dict) -> dict:
    """net_expectancy 리포트에서 판정 근거를 뽑는다. net_per_trade(원) → ret% 환산."""
    if not isinstance(report, dict):
        raise ValueError("리포트가 JSON 객체가 아니다")
    total = report.get("total") or {}
    ret_stat = report.get("return_stats") or {}
    missing = [k for k in ("net_per_trade",) if k not in total]
    missing += [k for k in ("n", "mean_notional", "sd", "t", "ci95_low", "ci95_high")
                if k not in ret_stat]
    if missing:
        raise ValueError("리포트 키 부족: %s — net_expectancy.py 를 먼저 실행하라" % ", ".join(missing))
    if not ret_stat["n"]:
        raise ValueError("리포트 표본이 비어 있다(n=0) — 판정 불가")
    mean_notional = ret_stat["mean_notional"]
    if not mean_notional:
        raise ValueError("mean_notional 이 0 이라 net_per_trade 환산 불가")
    return {
        "n": ret_stat["n"],
        "net_per_trade": total["net_per_trade"],
        "mean_notional": mean_notional,
        "ret_pct": total["net_per_trade"] / mean_notional * 100.0,
        "sd": ret_stat["sd"],
        "t": ret_stat["t"],
        "ci95_low": ret_stat["ci95_low"],
        "ci95_high": ret_stat["ci95_high"],
        "sample_since": report.get("since"),
    }


def judge(store_path_arg: str, rule_id: str, evidence: dict,
          decided_at: str | None = None) -> dict:
    """기존 항목의 status/decided_at/evidence 만 갱신(재실행 안전, 항목 수 불변)."""
    store = load_store(store_path_arg)
    item = next((i for i in store["items"] if i.get("id") == rule_id), None)
    if item is None:
        raise ValueError("등록되지 않은 id 다: %s (register 먼저)" % rule_id)
    item["status"] = judge_item(item, evidence)
    item["decided_at"] = decided_at or datetime.now().isoformat(timespec="seconds")
    item["evidence"] = evidence
    save_store(store_path_arg, store)
    return item


def _self_claim(table: str, source_rows: int, claimed_rows: int,
                persisted_rows: int, note: str) -> bool:
    """dq_claim.record_claim 재사용 자기신고. 실패는 stderr 로그 후 False — 판정을 깨지 않는다."""
    try:
        conn = dq_claim._open_conn()
    except Exception as exc:
        LOG.warning("자기신고 커넥션 실패(%s: %s)", type(exc).__name__, exc)
        return False
    try:
        dq_claim.record_claim(conn, "rule_protocol", table, claimed_rows=claimed_rows,
                              persisted_rows=persisted_rows, source_rows=source_rows, note=note)
        return True
    except Exception as exc:
        LOG.warning("자기신고 기록 실패(%s: %s)", type(exc).__name__, exc)
        return False
    finally:
        conn.close()


def _persisted_count(path: str, rule_id: str) -> int:
    return sum(1 for i in load_store(path)["items"] if i.get("id") == rule_id)


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ap = argparse.ArgumentParser(prog="rule_protocol")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_reg = sub.add_parser("register", help="규칙 등록(중복 거부)")
    p_reg.add_argument("--id", required=True)
    p_reg.add_argument("--hypothesis", required=True)
    p_reg.add_argument("--metric", default=SUPPORTED_METRIC)
    p_reg.add_argument("--target", type=float, required=True)
    p_reg.add_argument("--min-n", dest="min_n", type=int, required=True)
    sub.add_parser("list", help="등록 규칙 목록")
    p_status = sub.add_parser("status", help="규칙 상세")
    p_status.add_argument("rule_id")
    p_judge = sub.add_parser("judge", help="net_expectancy 리포트 실측으로 3분기 판정")
    p_judge.add_argument("rule_id")
    p_judge.add_argument("--data", default=DEFAULT_REPORT)
    args = ap.parse_args(argv)
    path = store_path()

    if args.cmd == "register":
        try:
            item = register(path, args.id, args.hypothesis, args.metric, args.target, args.min_n)
        except ValueError as exc:
            print("register 실패: %s" % exc, file=sys.stderr)
            return 1
        persisted = _persisted_count(path, item["id"])
        claimed = _self_claim("rule_protocol_register", source_rows=1, claimed_rows=1,
                              persisted_rows=persisted, note="id=%s" % item["id"])
        print("[claim] rule_protocol register → source=1 claimed=1 persisted=%s%s"
              % (persisted, "" if claimed else " (DQ 미기록)"))
        print("등록: %s  %s  target=+%.2f%%  min_n=%d  →  %s"
              % (item["id"], item["metric"], item["target"], item["min_n"], path))
        return 0

    if args.cmd == "list":
        store = load_store(path)
        if not store["items"]:
            print("등록된 규칙 없음: %s" % path)
            return 0
        print("규칙 목록 (%s, %d건):" % (path, len(store["items"])))
        for item in store["items"]:
            line = "  %-8s %-12s %s target=%+.2f%% min_n=%d 등록 %s" % (
                item["id"], item["status"], item["metric"], item["target"],
                item["min_n"], item["registered_at"])
            ev = item.get("evidence")
            if ev:
                line += "  n=%s" % ev.get("n")
                if ev.get("ret_pct") is not None:
                    line += " ret%%=%+.3f" % ev["ret_pct"]
                line += " 판정 %s" % item.get("decided_at")
            print(line)
        return 0

    if args.cmd == "status":
        store = load_store(path)
        item = next((i for i in store["items"] if i.get("id") == args.rule_id), None)
        if item is None:
            print("등록되지 않은 id: %s" % args.rule_id, file=sys.stderr)
            return 1
        print(json.dumps(item, ensure_ascii=False, indent=2))
        return 0

    if args.cmd == "judge":
        try:
            with open(args.data, encoding="utf-8") as f:
                report = json.load(f)
            evidence = evidence_from_report(report)
        except (OSError, ValueError) as exc:
            print("judge 실패: 리포트 로드/환산 오류 — %s" % exc, file=sys.stderr)
            print("net_expectancy.py 를 먼저 실행하라: %s" % args.data, file=sys.stderr)
            return 2
        try:
            item = judge(path, args.rule_id, evidence)
        except ValueError as exc:
            print("judge 실패: %s" % exc, file=sys.stderr)
            return 1
        ev = item["evidence"]
        print("판정: %s → %s  (n=%s, min_n=%s)" % (item["id"], item["status"], ev["n"], item["min_n"]))
        def _f(value, fmt):
            return fmt % value if isinstance(value, (int, float)) else "n/a"

        print("  ret%%=%s  sd=%s  t=%s  95%%CI [%s, %s]  sample_since=%s"
              % (_f(ev.get("ret_pct"), "%+.3f"), _f(ev.get("sd"), "%.2f"), _f(ev.get("t"), "%.2f"),
                 _f(ev.get("ci95_low"), "%.2f"), _f(ev.get("ci95_high"), "%+.2f"),
                 ev.get("sample_since") or "n/a"))
        _self_claim("rule_protocol_judge", source_rows=1, claimed_rows=1, persisted_rows=1,
                    note="id=%s verdict=%s" % (item["id"], item["status"]))
        return 0

    ap.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
