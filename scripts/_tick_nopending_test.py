#!/usr/bin/env python3
"""틱이 '실행 가능한 pending 없음'을 부하 사유로 **가리지 않는지** 회귀 검사.

왜(실측 2026-12-03 00~04시): pending 6건이 전부 not_before 달력 게이트였는데, tick() 이
guards() 를 먼저 호출해 load1>4.5 로 조기 반환하는 바람에 6시간 내리 '대기: 부하 과다'만
보고됐다. 사람은 '부하가 풀리면 실험이 돈다'로 오독했지만 실제로는 가장 이른 게이트가
그날 19:30 이었다(부하와 무관). 큐가 달력으로 막힌 사실은 부하와 독립으로 보고돼야 한다.

실행: python3 scripts/_tick_nopending_test.py
"""
import io
import sys
from contextlib import redirect_stdout

sys.path.insert(0, "scripts")
import model_engineer_cycle as m  # noqa: E402


def main() -> int:
    ok = True

    # ① 실행 가능한 항목이 없고 부하도 과다 → 두 사실이 **모두** 보여야 한다
    orig_next, orig_guard = m.next_item, m.guards
    try:
        m.next_item = lambda *a, **k: None
        m.guards = lambda *a, **k: (False, "부하 과다 load1=9.99 > 4.5 (테스트)")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc = m.tick(False)
        out = buf.getvalue()
    finally:
        m.next_item, m.guards = orig_next, orig_guard

    a = rc == 0 and "실행 가능한 pending 항목 없음" in out
    print(f"[A] pending 없음이 부하 사유에 가려지지 않음: {'PASS' if a else 'FAIL'} · rc={rc}")
    if not a:
        print("    --- tick 출력 ---")
        print(out[-800:])
    ok &= a

    b = "대기: 부하 과다" not in out
    print(f"[B] pending 이 없으면 부하 대기 문구로 끝나지 않음: {'PASS' if b else 'FAIL'}")
    ok &= b

    # ② 실행 가능한 항목이 있으면 부하 가드가 여전히 막아야 한다(가드 우회 금지)
    orig_next, orig_guard = m.next_item, m.guards
    try:
        m.next_item = lambda *a, **k: {"id": "TEST", "title": "t", "priority": 1}
        m.guards = lambda *a, **k: (False, "부하 과다 load1=9.99 (테스트)")
        buf = io.StringIO()
        with redirect_stdout(buf):
            rc2 = m.tick(False)
        out2 = buf.getvalue()
    finally:
        m.next_item, m.guards = orig_next, orig_guard

    c = rc2 == 0 and "대기: 부하 과다" in out2 and "시작: TEST" not in out2
    print(f"[C] 항목이 있으면 부하 가드가 여전히 차단: {'PASS' if c else 'FAIL'}")
    if not c:
        print("    --- tick 출력 ---")
        print(out2[-600:])
    ok &= c

    print("\n전체:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
