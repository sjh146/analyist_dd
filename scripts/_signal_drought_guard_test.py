"""CG631 자체점검 — 신호 가뭄 가드(day_guard.check_and_report_signal_drought).

검사 항목
  A. 순수 판정 8건(0 신호 · 20% 미만 · 정상 · 기준선 부족 · 입력 없음 · 경계값)
  B. 증거 파일 규약 4건(가뭄일 때만 파일 · 파일명 · 내용 · 디렉터리 불변)
  C. 배선 3건(app/main.py 에 호출·storage 메서드·임포트가 실제로 있는가)
  D. 실 DB 백테스트 — 2026-11-10~12-01 날짜별 conf≥0.55 신호 수로 가드가
     **12-01 만** 가뭄으로 잡는지(전일 11-30 등은 통과) 확인.

실행: docker exec stock_xgboost_ml sh -c 'cd /app && PYTHONPATH=/app python -u scripts/_signal_drought_guard_test.py'
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, "/app")

PASS = FAIL = 0


def check(name, cond, detail=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"PASS {name}")
    else:
        FAIL += 1
        print(f"FAIL {name} {detail}")


def main() -> int:
    from app.inference import day_guard as dg

    # A. 순수 판정
    r = dg.signal_drought_reason
    check("A1 0신호 → zero_signals", r(0, 150) == "zero_signals")
    check("A2 기준선 20% 미만 → below_baseline", r(20, 150) == "below_baseline")
    check("A3 기준선의 21% → 정상", r(32, 150) is None)
    check("A4 기준선 == 경계(30/150=20%) → 정상(미만만)", r(30, 150) is None)
    check("A5 기준선 부족(<20) → 판정 안 함", r(0, 19) is None)
    check("A6 기준선 없음 → None", r(0, None) is None)
    check("A7 신호 수 없음 → None", r(None, 150) is None)
    check("A8 신호 0·기준선 정확히 20 → zero_signals", r(0, 20) == "zero_signals")

    # B. 증거 파일 규약
    with tempfile.TemporaryDirectory() as td:
        out_no = dg.check_and_report_signal_drought(150, [140, 160], date="2026-11-30", report_dir=td)
        check("B1 정상일 → 파일 없음", not os.listdir(td), out_no)
        out_fire = dg.check_and_report_signal_drought(
            0, [150, 117, 200], date="2026-12-01", n_predictions=3170, report_dir=td
        )
        files = os.listdir(td)
        check("B2 가뭄일 → 파일 1개", len(files) == 1, files)
        check("B3 파일명 규약", files and files[0] == "signal_drought_2026-12-01.json", files)
        if files:
            d = json.load(open(os.path.join(td, files[0])))
            check(
                "B4 내용(사유·기준선·신호수)",
                d.get("reason") == "zero_signals" and d.get("n_signals") == 0
                and d.get("baseline_median") == 150.0 and d.get("n_predictions") == 3170,
                d,
            )
        else:
            check("B4 내용(사유·기준선·신호수)", False, "파일 없음")
        check("B5 정상일 out 는 drought=False", out_no.get("drought") is False and out_fire.get("drought") is True)

    # C. 배선
    main_src = open("/app/app/main.py").read()
    storage_src = open("/app/app/storage/postgres_storage.py").read()
    check("C1 main 배선", "check_and_report_signal_drought(" in main_src)
    check("C2 storage 메서드", "def recent_signal_counts(" in storage_src)
    check("C3 main 임포트", "check_and_report_signal_drought,\n" in main_src)

    # D. 실 DB 백테스트
    from app.storage.postgres_storage import PostgresStorage

    pg = PostgresStorage()
    rows = pg.recent_signal_counts("2026-12-02", 0.55, limit=25) or []
    if not rows:
        check("D1 DB 조회", False, "행 없음")
    else:
        by_date = {r["date"]: r["n_signals"] for r in rows}
        base = [v for k, v in sorted(by_date.items()) if k < "2026-12-01"]
        med = sorted(base)[len(base) // 2] if base else None
        check("D1 DB 에 12-01 행 존재", "2026-12-01" in by_date, by_date)
        check("D2 12-01 신호 0", by_date.get("2026-12-01") == 0, by_date.get("2026-12-01"))
        check("D3 12-01 만 가뭄", dg.signal_drought_reason(by_date.get("2026-12-01"), med) == "zero_signals")
        check("D4 11-30 은 정상", dg.signal_drought_reason(by_date.get("2026-11-30"), med) is None,
              (by_date.get("2026-11-30"), med))
        print("  실측 신호수:", {k: by_date[k] for k in sorted(by_date)})
        print("  기준선 중앙값(12-01 이전):", med)

    print(f"\n{PASS} PASS / {FAIL} FAIL")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
