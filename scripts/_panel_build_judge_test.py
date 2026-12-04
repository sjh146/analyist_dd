#!/usr/bin/env python3
"""metric 'panel_build' 파서·판정기 자체점검.

왜: wf_wave.build_panel 은 요약 JSON 을 남기지 않아, 구동기가 rc=0 완주를 '판정불가
(parser 없음)'로 닫고 needs_setup 으로 되돌렸다(2026-11-29 CG551: 40,140페어 빌드가 원장에서
결론 없이 사라지고 CG571 depends_on 이 영구 차단). 파서를 배선했으니 **실제 파일 상태**로
판정이 나오는지 고정한다 — 로그 문구(자기신고)가 아니라 산출물이 근거여야 한다.

검증: python3 scripts/_panel_build_judge_test.py  (전부 PASS 여야 한다)
"""
import importlib.util
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
spec = importlib.util.spec_from_file_location("mec", os.path.join(HERE, "model_engineer_cycle.py"))
mec = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mec)

import numpy as np

fails = []


def check(name, cond, extra=""):
    print(f"{'PASS' if cond else 'FAIL'} {name}{(' — ' + extra) if (extra and not cond) else ''}")
    if not cond:
        fails.append(name)


def make_panel(dirpath, name, dates, codes, meta=None):
    path = os.path.join(dirpath, name)
    np.savez_compressed(path, X=np.zeros((len(dates), 2), dtype=np.float32),
                        feature_names=np.array(["a", "b"]), dates=np.array(dates),
                        codes=np.array(codes), price=np.ones(len(dates)))
    if meta is not None:
        with open(path + mec._PANEL_META_SUFFIX, "w", encoding="utf-8") as f:
            json.dump(meta, f)
    return path


def item_for(path, min_date=None):
    it = {"id": "T1", "metric": "panel_build",
          "command": "docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/wf_wave.py "
                     f"--days 420 --limit 150 --panel {path}'"}
    if min_date:
        it["success_min_date"] = min_date
    return it


def main():
    with tempfile.TemporaryDirectory() as td:
        missing = os.path.join(td, "nope.npz")
        p = mec.parse_by_metric(item_for(missing), "", 0.0)
        v, d, _ = mec.judge_by_metric(item_for(missing), p)
        check("① 파일 없음 = 실행실패", v == "실행실패", f"{v} / {d}")

        ds = ["2025-10-13", "2026-11-27", "2026-11-28"]
        p2_path = make_panel(td, "legacy.npz", ds, ["000150", "000150", "005930"])
        p = mec.parse_by_metric(item_for(p2_path), "", 0.0)
        check("②-1 npz 폴백 행수", p.get("n_rows") == 3, str(p.get("n_rows")))
        check("②-2 npz 폴백 마지막거래일", p.get("last_date") == "2026-11-28", str(p.get("last_date")))
        check("②-3 npz 폴백 종목수", p.get("n_codes") == 2, str(p.get("n_codes")))
        v, d, _ = mec.judge_by_metric(item_for(p2_path, min_date="2026-11-09"), p)
        check("②-4 문턱 충족 = 패널 완성", v == "패널 완성", f"{v} / {d}")

        stale_win = make_panel(td, "oldwin.npz", ["2026-09-01", "2026-09-23"], ["000150", "000150"],
                               meta={"n_rows": 2, "n_codes": 1, "start_date": "2026-09-01",
                                     "end_date_actual": "2026-09-23", "universe": "prod",
                                     "limit": 150, "days": 420, "end_date": "2026-12-05"})
        p = mec.parse_by_metric(item_for(stale_win), "", 0.0)
        check("③-1 사이드카 우선", p.get("last_date") == "2026-09-23", str(p.get("last_date")))
        v, d, _ = mec.judge_by_metric(item_for(stale_win, min_date="2026-11-09"), p)
        check("③-2 창이 낡음 = 측정불가", v.startswith("측정불가"), f"{v} / {d}")

        p_path = make_panel(td, "reuse.npz", ["2026-11-27"], ["000150"],
                            meta={"n_rows": 1, "n_codes": 1, "end_date_actual": "2026-11-27"})
        future_floor = time.time() + 60
        p = mec.parse_by_metric(item_for(p_path), "", future_floor)
        v, d, _ = mec.judge_by_metric(item_for(p_path), p)
        check("④ 옛 파일 재사용 검출", v.startswith("패널 미갱신"), f"{v} / {d}")

        it5 = {"id": "T5", "metric": "panel_build", "command": "docker exec x sh -c 'echo hi'"}
        p = mec.parse_by_metric(it5, "", 0.0)
        v, d, _ = mec.judge_by_metric(it5, p)
        check("⑤ --panel 없음 = 판정불가", v == "판정불가", f"{v} / {d}")

        it6 = {"id": "T6", "metric": "panel_build",
               "command": "docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/wf_wave.py "
                          "--days 420 --limit 150 --universe prod --panel /app/app/models/wf/panel_prod200_v6o.npz "
                          "--end-date 2026-12-05'"}
        p = mec.parse_by_metric(it6, "", 0.0)
        check("⑥ /app → 호스트 경로 사상",
              "panel_prod200_v6o.npz" in str(p.get("panel_path")), str(p.get("panel_path")))
        v, d, _ = mec.judge_by_metric(it6, p)
        check("⑥-2 실존 패널 판정 산출", v in ("패널 완성", "측정불가 — 창이 문턱보다 낡음"), f"{v} / {d}")
        print("   실측 판정:", v, "—", d[:160])

        obj = os.path.join(td, "objpanel.npz")
        np.savez_compressed(obj, X=np.zeros((3, 2), dtype=np.float32),
                            feature_names=np.array(["a", "b"]),
                            dates=np.array(["2025-10-13", "2026-11-27", "2026-11-26"], dtype=object),
                            codes=np.array(["000150", "000150", "005930"], dtype=object),
                            price=np.ones(3))
        p = mec.parse_by_metric(item_for(obj), "", 0.0)
        check("⑦-1 object npz 행수", p.get("n_rows") == 3, f"{p.get('n_rows')} / {p.get('npz_error')}")
        check("⑦-2 object npz 마지막거래일", p.get("last_date") == "2026-11-27", str(p.get("last_date")))
        v, d, _ = mec.judge_by_metric(item_for(obj, min_date="2026-11-09"), p)
        check("⑦-3 object npz 문턱 충족 = 패널 완성", v == "패널 완성", f"{v} / {d}")

        fut = make_panel(td, "futureclaim.npz", ["2026-09-01", "2026-09-23"], ["000150", "000150"],
                         meta={"n_rows": 2, "n_codes": 1, "start_date": "2026-09-01",
                               "end_date_actual": "2026-12-05", "end_date": "2026-12-05",
                               "universe": "prod", "limit": 150, "days": 420})
        p = mec.parse_by_metric(item_for(fut), "", 0.0)
        check("⑧-1 npz 실제값 우선", p.get("last_date") == "2026-09-23", str(p.get("last_date")))
        check("⑧-2 주장 불일치 기록", p.get("meta_claim_last_date") == "2026-12-05",
              str(p.get("meta_claim_last_date")))
        v, d, _ = mec.judge_by_metric(item_for(fut, min_date="2026-11-09"), p)
        check("⑧-3 미래 주장으로 문턱 통과 금지", v.startswith("측정불가"), f"{v} / {d}")

        # ⑨ 빌드 전용 런처(`--panel-out`)도 산출물 포인터로 인식해야 한다
        #    (실측 2026-12-04 22:2x CG670: `--panel-out` 만 쓰는 항목이 파서에서 '경로 없음'으로 닫혔다).
        pout = make_panel(td, "panelout.npz", ["2025-10-13", "2026-11-17"], ["000150", "005930"])
        it9 = {"id": "T9", "metric": "panel_build",
               "command": "docker exec stock_xgboost_ml sh -c 'cd /app && python -u /app/scripts/cg669_build_panel.py "
                          f"--panel-out {pout} --codes-file /app/reports/overnight/panel_universe_liq250.txt "
                          "--days 470 --end-date 2026-11-17 --limit 250'"}
        p = mec.parse_by_metric(it9, "", 0.0)
        check("⑨-1 --panel-out 경로 인식", p.get("error") is None and p.get("n_rows") == 2,
              f"{p.get('error')} / rows={p.get('n_rows')}")
        v, d, _ = mec.judge_by_metric(it9, p)
        check("⑨-2 --panel-out 빌드 판정", v == "패널 완성", f"{v} / {d}")

        # ⑩ `--panel=` (등호 형태) 도 동일하게 인식
        it10 = {"id": "T10", "metric": "panel_build",
                "command": f"docker exec stock_xgboost_ml sh -c 'cd /app && python -u scripts/wf_wave.py --panel={pout}'"}
        p = mec.parse_by_metric(it10, "", 0.0)
        check("⑩-1 --panel= 경로 인식", p.get("error") is None and p.get("n_rows") == 2, f"{p.get('error')}")

    print(f"\n{len(fails)} FAIL" if fails else "\n전부 PASS")
    return 1 if fails else 0


if __name__ == "__main__":
    sys.exit(main())
