#!/usr/bin/env python3
"""CG677 후속 — 호가 응답 파싱 수리(읽기 전용).

기존 _cg677_micro_probe.py 는 call() 이 d["output"] 만 돌려주는 공용 헬퍼를 쓰는데
inquire-asking-price-exp-ccn / inquire-price 는 output1·output2 로 응답하기 때문에
'필드 0개'로 오탐했다(2026-12-05 07:09 기록). 여기서는 raw dict 를 직접 받아
output1(호가 10단)·output2(예상체결) 를 실제로 센다.

사용: python3 scripts/_cg677_micro_probe2.py [--codes 005930,000660] [--out data/reports/cg677_micro_probe2.json]
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kis_program_trading_collect as K  # noqa: E402

BASE = "https://openapi.koreainvestment.com:9443"


def raw_get(appkey, appsecret, token, path, tr_id, params):
    from urllib.parse import urlencode
    url = BASE + path + "?" + urlencode(params)
    args = ["--request", "GET", "--url", url]
    for k, v in {"authorization": f"Bearer {token}", "appkey": appkey, "appsecret": appsecret,
                 "tr_id": tr_id, "content-type": "application/json; charset=utf-8"}.items():
        args += ["--header", f"{k}: {v}"]
    status, out = K.curl(args)
    try:
        return status, json.loads(out)
    except Exception:  # noqa: BLE001
        return status, {"_raw": out[:300]}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--codes", default="005930,000660")
    ap.add_argument("--out", default="data/reports/cg677_micro_probe2.json")
    a = ap.parse_args()

    env = K.load_env()
    appkey, appsecret = env.get("KIS_APP_KEY", ""), env.get("KIS_APP_SECRET", "")
    if not (appkey and appsecret):
        print("KIS_APP_KEY/KIS_APP_SECRET 미설정")
        return 2
    token = K.get_token(appkey, appsecret, BASE)

    res = {"ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "codes": {}}
    for code in [c.strip() for c in a.codes.split(",") if c.strip()]:
        entry = {}
        st, d = raw_get(appkey, appsecret, token,
                        "/uapi/domestic-stock/v1/quotations/inquire-asking-price-exp-ccn",
                        "FHKST01010200", {"FID_COND_MRKT_DIV_CODE": "UN", "FID_INPUT_ISCD": code})
        o1 = d.get("output1") or {}
        o2 = d.get("output2") or {}
        ask = {k: o1.get(k) for k in o1 if k.startswith(("askp", "bidp"))}
        nz = {k: v for k, v in ask.items() if str(v).strip() not in ("", "0", "0.00")}
        entry["asking"] = {
            "http": st, "rt_cd": d.get("rt_cd"), "msg": str(d.get("msg1"))[:80],
            "output1_fields": len(o1), "output2_fields": len(o2),
            "ask_bid_nonzero": len(nz), "sample_nonzero": dict(list(nz.items())[:12]),
            "exp_ccn": {k: o2.get(k) for k in
                        ("antc_cnpr", "antc_vol", "antc_cntg_vrss", "antc_cntg_vrss_sign") if k in o2},
            "total_qty": {k: o1.get(k) for k in
                          ("total_askp_rsqn", "total_bidp_rsqn", "ntby_aspr_rsqn") if k in o1},
            "loan_foreign_prog": {k: o1.get(k) for k in
                                  ("whol_loan_rmnd_rate", "frgn_hldn_qty", "pgtr_ntby_qty") if k in o1},
        }
        st2, d2 = raw_get(appkey, appsecret, token,
                          "/uapi/domestic-stock/v1/quotations/inquire-price",
                          "FHKST01010100", {"FID_COND_MRKT_DIV_CODE": "UN", "FID_INPUT_ISCD": code})
        o = d2.get("output") or {}
        entry["price"] = {"http": st2, "rt_cd": d2.get("rt_cd"), "fields": len(o),
                          "has_cttr": "cttr" in o,
                          "pick": {k: o.get(k) for k in
                                   ("stck_prpr", "prdy_ctrt", "acml_vol", "whol_loan_rmnd_rate",
                                    "frgn_hldn_qty", "pgtr_ntby_qty", "hts_avls") if k in o}}
        res["codes"][code] = entry
        print(f"[{code}] asking http={st} rt_cd={d.get('rt_cd')} fields={len(o1)}/{len(o2)} "
              f"nonzero_ask_bid={len(nz)} exp={entry['asking']['exp_ccn']}", flush=True)

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    with open(a.out, "w", encoding="utf-8") as f:
        json.dump(res, f, ensure_ascii=False, indent=1)
    print("saved", a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
