#!/usr/bin/env python3
"""sync_exit_prices 무음 실패 판정기 (R59).

배경(2026-12-02 실측): 마감 후 15:47 에 브리지/Creon 링크가 끊긴 채로 돌면
`fixed 0 of N` + rc=0 으로 정상 종료한다. '정정할 것이 없음'과 '브로커 사전이 비어
아무것도 못 고침'이 같은 줄로 보여 손익이 낙관 편향된다. 래퍼에 health/WARN/ERROR
로그를 넣은 뒤로는 로그만으로 두 경우가 구분되므로, 이 스크립트가 그 로그를 판정한다.

판정값(마지막 줄 = 숫자 단독, eval_check 규약):
  최근 WINDOW_DAYS 안의 '나쁜 실행 수'
    · ERROR 줄이 있는 실행 (미연결 + 정정 0행)
    · '브로커 미연결' WARN 이 있는 실행
  (평일인데 실행 블록이 없는 날은 정보로만 찍고 판정값에 더하지 않는다 — 휴장일 오탐 방지)
  목표: 0 (check_target op="<=", value=0)

측정 불가(로그 파일 없음)만 rc=1. 나쁜 실행이 있어도 측정은 된 것이므로 rc=0.
"""
import os
import re
import sys
from datetime import datetime, timedelta

LOG = os.environ.get("SYNC_EXIT_LOG", "/home/jhshi/analyist_dd/reports/cron_sync_exit_prices.log")
WINDOW_DAYS = int(os.environ.get("WINDOW_DAYS", "3"))

START_RE = re.compile(r"^\[(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})\] sync_exit_prices")


def parse_blocks(path):
    blocks = []
    cur = None
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for raw in fh:
            line = raw.rstrip("\r\n")
            m = START_RE.match(line)
            if m:
                cur = {"ts": datetime.strptime(f"{m.group(1)} {m.group(2)}", "%Y-%m-%d %H:%M:%S"),
                       "lines": []}
                blocks.append(cur)
                continue
            if cur is not None:
                cur["lines"].append(line)
    return blocks


def judge(block):
    """(bad?, reason)"""
    body = "\n".join(block["lines"])
    if "ERROR" in body:
        return True, "ERROR"
    if "WARN" in body and "미연결" in body:
        return True, "WARN:미연결"
    return False, "ok"


def main():
    if not os.path.exists(LOG):
        print(f"측정 불가: 로그 없음 {LOG}")
        return 1
    now = datetime.now()
    since = (now - timedelta(days=WINDOW_DAYS)).date()
    blocks = [b for b in parse_blocks(LOG) if b["ts"].date() >= since]

    bad = 0
    for b in blocks:
        is_bad, why = judge(b)
        if is_bad:
            bad += 1
        print(f"  {b['ts']:%Y-%m-%d %H:%M} {why}")

    # 평일인데 실행 블록이 아예 없는 날은 **정보로만** 찍는다(판정값에 더하지 않는다).
    #   이유: 휴장일·로그 절단·크론 시각 변경이 섞여 '항상 1' 이 되는 문턱은 문턱이 아니다.
    #   크론 미기동은 신선도 메트릭과 R59 원장 attempts 로 따로 본다.
    have = {b["ts"].date() for b in blocks}
    d = since
    missing = []
    while d <= now.date():
        if d.weekday() < 5 and d not in have and d != now.date():
            missing.append(str(d))
        d += timedelta(days=1)
    if missing:
        print(f"  [정보] 실행 블록 없는 평일: {', '.join(missing)} (휴장/로그절단 가능 — 판정값 미포함)")

    print(f"창 {WINDOW_DAYS}일 · 실행 블록 {len(blocks)}개 · 나쁜 실행 {bad}개")
    print(bad)
    return 0


if __name__ == "__main__":
    sys.exit(main())
