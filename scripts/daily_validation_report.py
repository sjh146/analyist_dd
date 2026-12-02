"""일일 검증 리포트 — 라이브 성과·R004 포워드·규칙 프로토콜·다음 가설을 한 장으로.

WHY: 2026-12-02 사용자 지시("내일도 계속 테스트 검증하고 피드백해줘"). 매일 장 마감 후
① 오늘 라이브 결과 ② R004 포워드 원장(체결 슬리피지 포함) ③ 규칙 프로토콜 판정 상태
④ 다음 검증할 가설을 한 화면에 모아, 판단이 감이 아니라 누적 통계로 이어지게 한다.

사용: /usr/bin/python3 scripts/daily_validation_report.py [--json out.json]
종료코드: 0 정상 · 1 데이터 없음(원장·리포트 미생성)
"""

from __future__ import annotations

import argparse
import json
import math
import os
import statistics
import sys
import urllib.error
import urllib.request
from datetime import date, datetime

PROJ = "/home/jhshi/analyist_dd"
LEDGER = os.path.join(PROJ, "data/reports/overnight_forward_test/ledger.jsonl")
NET_REPORT = os.path.join(PROJ, "data/reports/net_expectancy.json")
PROTOCOL = os.path.join(PROJ, "docs/RULE_PROTOCOL.json")
QUEUE = os.path.join(PROJ, "docs/HYPOTHESIS_QUEUE.json")
BRIDGE = "http://127.0.0.1:8100"

C1_MIN = 0.05
C2_MAX = 0.10


def bridge(path: str) -> dict | None:
    try:
        with urllib.request.urlopen(BRIDGE + path, timeout=8) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
        print(f"[report] 브리지 {path} 조회 실패: {exc}", file=sys.stderr)
        return None


def load_json(path: str) -> dict | None:
    if not os.path.exists(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[report] {path} 읽기 실패: {exc}", file=sys.stderr)
        return None


def load_ledger() -> list[dict]:
    rows: list[dict] = []
    if not os.path.exists(LEDGER):
        return rows
    with open(LEDGER, encoding="utf-8") as fh:
        for lineno, line in enumerate(fh, 1):
            text = line.strip()
            if not text:
                continue
            try:
                rows.append(json.loads(text))
            except json.JSONDecodeError as exc:
                print(f"[report] 원장 {lineno}행 파싱 실패: {exc}", file=sys.stderr)
    return rows


def fmt(value, digits: int = 2, suffix: str = "") -> str:
    if isinstance(value, (int, float)):
        return f"{value:+.{digits}f}{suffix}"
    return "n/a"


def section_account(bal: dict | None) -> list[str]:
    out = ["**① 계좌**"]
    if not bal:
        out.append("```\n브리지 무응답 — 계좌 확인 불가\n```")
        return out
    b = bal.get("balance") or {}
    parts = []
    if isinstance(b.get("equity"), (int, float)):
        parts.append(f"equity {b['equity']:,.0f}원")
    parts.append(f"보유 {b.get('positions_count', '?')}종목")
    out.append("```\n" + " · ".join(parts) + "\n```")
    return out


def section_live(net: dict | None) -> list[str]:
    out = ["**② 라이브 누적 (net 기준)**"]
    if not net:
        out.append("```\nnet_expectancy 리포트 없음\n```")
        return out
    total = net.get("total") or {}
    rs = net.get("return_stats") or {}
    lines = [
        f"건수 {total.get('n', '?')} · net {total.get('net_pnl', 0):+,.0f}원 · 건당 {total.get('net_per_trade', 0):+,.0f}원",
        f"수익률 평균 {fmt(rs.get('mean'), 3, '%')} · t {fmt(rs.get('t'), 2)} · 95%CI [{fmt(rs.get('ci95_low'), 2)}, {fmt(rs.get('ci95_high'), 2)}]",
    ]
    out.append("```\n" + "\n".join(lines) + "\n```")
    return out


def section_forward(ledger: list[dict]) -> list[str]:
    out = ["**③ R004 오버나이트 포워드**"]
    settled = [r for r in ledger if r.get("status") == "settled" and r.get("net_pct") is not None]
    pending = [r for r in ledger if r.get("status") == "pending"]
    if not ledger:
        out.append("```\n원장 비어 있음 — 다음 거래일부터 적재\n```")
        return out
    lines = [f"기록 {len(ledger)}일 (settled {len(settled)} · pending {len(pending)})"]
    if settled:
        nets = [float(r["net_pct"]) for r in settled]
        slips = [float(r["sell_slippage"]) for r in settled if isinstance(r.get("sell_slippage"), (int, float))]
        mean_net = statistics.mean(nets)
        lines.append(f"평균 net {fmt(mean_net, 3, '%')} (기준 ≥ +{C1_MIN}%p) → {'충족' if mean_net >= C1_MIN else '미달'}")
        if slips:
            mean_slip = statistics.mean(slips) * 100
            lines.append(f"시가 슬리피지 평균 {fmt(mean_slip, 3, '%')} (기준 ≤ {C2_MAX}%) → {'충족' if abs(mean_slip) <= C2_MAX else '미달'}")
        wins = sum(1 for x in nets if x > 0)
        lines.append(f"승률 {100 * wins / len(nets):.1f}% · 최악 {fmt(min(nets), 2, '%')}")
    else:
        lines.append("settled 없음 — 20세션 판정 대기")
    out.append("```\n" + "\n".join(lines) + "\n```")
    return out


def section_protocol(proto: dict | None) -> list[str]:
    out = ["**④ 규칙 프로토콜**"]
    if not proto:
        out.append("```\nRULE_PROTOCOL.json 없음\n```")
        return out
    items = proto.get("items") or []
    counts: dict[str, int] = {}
    for it in items:
        key = str(it.get("status"))
        counts[key] = counts.get(key, 0) + 1
    out.append("```\n" + " · ".join(f"{k} {v}" for k, v in sorted(counts.items())) + "\n```")
    decided = [it for it in items if it.get("decided_at")]
    decided.sort(key=lambda x: str(x.get("decided_at")), reverse=True)
    for it in decided[:3]:
        ev = it.get("evidence") or {}
        ret = ev.get("ret_pct")
        out.append(f"  · {it.get('id')} [{it.get('status')}] n={ev.get('n', '?')} ret={fmt(ret, 3, '%')}")
    return out


def section_queue(queue: dict | None) -> list[str]:
    out = ["**⑤ 다음 검증 가설**"]
    if not queue:
        out.append("```\nHYPOTHESIS_QUEUE.json 없음\n```")
        return out
    items = [i for i in (queue.get("items") or []) if i.get("status") == "pending"]
    if not items:
        out.append("```\n대기 가설 없음 — 새 가설 등록 필요\n```")
        return out
    for it in items[:3]:
        out.append(f"  · {it.get('id')} {it.get('hypothesis')}")
    return out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--json", dest="json_out", default=None)
    args = parser.parse_args()

    bal = bridge("/balance")
    net = load_json(NET_REPORT)
    ledger = load_ledger()
    proto = load_json(PROTOCOL)
    queue = load_json(QUEUE)

    lines: list[str] = [f"## 검증 리포트 — {date.today().isoformat()} {datetime.now():%H:%M}"]
    lines += [""] + section_account(bal)
    lines += [""] + section_live(net)
    lines += [""] + section_forward(ledger)
    lines += [""] + section_protocol(proto)
    lines += [""] + section_queue(queue)
    print("\n".join(lines))

    if args.json_out:
        payload = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "account": bal,
            "net_expectancy": net,
            "forward_ledger": ledger,
            "protocol": proto,
            "queue": queue,
        }
        os.makedirs(os.path.dirname(args.json_out), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as fh:
            json.dump(payload, fh, ensure_ascii=False, default=str)

    return 0 if (net or ledger) else 1


if __name__ == "__main__":
    raise SystemExit(main())
