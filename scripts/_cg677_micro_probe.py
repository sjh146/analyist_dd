#!/usr/bin/env python3
"""CG677 선행 스모크(읽기 전용) — KIS 시세 응답에 미시구조 필드(체결강도·매수/매도 체결량·호가 잔량)가
실제로 오는지 1종목으로 확인한다. 쓰기·주문 없음. 승인 전 사전조사 전용.

사용:
  python3 scripts/_cg677_micro_probe.py [--code 005930] [--out data/reports/cg677_micro_probe.json]
"""
import argparse
import json
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kis_program_trading_collect as K  # noqa: E402  (토큰 캐시·net_guard 공용)

BASE = "https://openapi.koreainvestment.com:9443"
ENDPOINTS = [
    ("quote_price", "/uapi/domestic-stock/v1/quotations/inquire-price", "FHKST01010100"),
    ("ccnl", "/uapi/domestic-stock/v1/quotations/inquire-ccnl", "FHKST01010300"),
    ("asking", "/uapi/domestic-stock/v1/quotations/inquire-asking-price-exp-ccn", "FHKST01010200"),
]
KEYS_OF_INTEREST = ["cttr", "cntg_vol", "shnu_cntg_vol", "seln_cntg_vol",
                    "total_shnu_cntg_qty", "total_seln_cntg_qty", "shnu_rate", "seln_rate",
                    "askp1", "bidp1", "askp_rsqn1", "bidp_rsqn1",
                    "whol_loan_rmnd_rate", "frgn_hldn_qty", "pgtr_ntby_qty"]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--code", default="005930")
    ap.add_argument("--out", default="data/reports/cg677_micro_probe.json")
    a = ap.parse_args()

    base = os.environ.get("KIS_BASE_URL", BASE)
    env = K.load_env()
    appkey, appsecret = env.get("KIS_APP_KEY", ""), env.get("KIS_APP_SECRET", "")
    if not (appkey and appsecret):
        print("KIS_APP_KEY/KIS_APP_SECRET 미설정", flush=True)
        return 2
    token = K.get_token(appkey, appsecret, base)

    res = {"code": a.code, "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "endpoints": {}}
    for name, path, tr_id in ENDPOINTS:
        params = {"FID_COND_MRKT_DIV_CODE": "UN", "FID_INPUT_ISCD": a.code}
        try:
            out = K.call(appkey, appsecret, base, token, path, tr_id, params)
        except Exception as e:  # noqa: BLE001
            res["endpoints"][name] = {"error": f"{type(e).__name__}: {e}"}
            print(f"[{name}] ERR {type(e).__name__}: {e}", flush=True)
            continue
        o1 = out[0] if isinstance(out, list) and out else {}
        o2 = out[1:] if isinstance(out, list) and len(out) > 1 else []
        hit = {k: o1.get(k) for k in KEYS_OF_INTEREST if k in o1}
        res["endpoints"][name] = {
            "n_out": len(out) if isinstance(out, list) else 0,
            "output1_keys": sorted(o1.keys()) if isinstance(o1, dict) else [],
            "hits": hit,
            "sample_row": o2[0] if o2 and isinstance(o2[0], dict) else None,
        }
        print(f"[{name}] rows={len(out) if isinstance(out, list) else 0} "
              f"keys={len(o1) if isinstance(o1, dict) else 0} hits={sorted(hit)}", flush=True)

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    json.dump(res, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("saved", a.out, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
