#!/usr/bin/env python3
"""kis_micro_snapshot.py — 장중 미시구조(호가 잔량 균형) 스냅샷 수집기 [CG677 REST 갈래]

왜: 25사이클 무개선 후 남은 유일한 미수집 정보계열이 장중 미시구조다. 가격·거래량에서
파생 불가한 '호가 잔량 불균형'은 REST(inquire-asking-price-exp-ccn)로 즉시 얻을 수 있고
(실측 2026-12-05 20:4x: output1 71필드 · ask/bid 비영 60개 · total/ntby 잔량 제공),
체결강도(cttr)는 이 엔드포인트에 없다(웹소켓 전용) — 그 축은 별건이다.

저장: **DB 스키마를 건드리지 않는다** — data/micro/YYYY-MM-DD.jsonl 파일 append.
      (헌장: 운영 DB 스키마 변경은 사람 승인. 파일 적재로 시작해 승인 후 테이블로 옮긴다.)
      같은 (slot, code) 는 중복 append 하지 않는다(재기동·재실행 안전).

사용:
  # 1회 스냅샷(검증용)
  python3 scripts/kis_micro_snapshot.py --once --limit 5 --force
  # 장중 5분 루프(크론/세션에서)
  python3 scripts/kis_micro_snapshot.py --loop --interval-min 5
  # 요약만
  cat data/reports/micro_snapshot_summary.json

필드: askp{1..10}/bidp{1..10} · askp_rsqn{1..10}/bidp_rsqn{1..10} · total_askp/bidp_rsqn ·
      ntby_aspr_rsqn · 예상체결(antc_cnpr/antc_vol) · 융자잔고비율·외국인보유·프로그램순매수(별도 콜)
파생: obi1 · obi10 · spread_bp · ask_depth_ratio10
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, time as dtime
from urllib.parse import urlencode

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kis_program_trading_collect as K  # noqa: E402

BASE = "https://openapi.koreainvestment.com:9443"
ASKING = ("/uapi/domestic-stock/v1/quotations/inquire-asking-price-exp-ccn", "FHKST01010200")
PRICE = ("/uapi/domestic-stock/v1/quotations/inquire-price", "FHKST01010100")
MKTOPEN, MKTCLOSE = dtime(9, 0), dtime(15, 30)


def _num(v):
    s = str(v if v is not None else "").strip().replace(",", "")
    if not s or s in ("-", "0.00"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def raw_get(appkey, appsecret, token, path, tr_id, params):
    url = BASE + path + "?" + urlencode(params)
    args = ["--request", "GET", "--url", url]
    for k, v in {"authorization": f"Bearer {token}", "appkey": appkey, "appsecret": appsecret,
                 "tr_id": tr_id, "content-type": "application/json; charset=utf-8"}.items():
        args += ["--header", f"{k}: {v}"]
    g = K._guard(appkey)
    if g is not None:
        g.acquire()
    status, out = K.curl(args)
    if g is not None:
        g.note(status, out)
    if status in (401, 403, 429) or status >= 500:
        raise K.KisError(f"{path} HTTP {status}")
    return status, json.loads(out)


def universe_codes(panel, limit=None, codes=None):
    if codes:
        out = [c.strip() for c in codes.split(",") if c.strip()]
        return out[:limit] if limit else out
    import numpy as np
    z = np.load(panel, allow_pickle=True)
    last = max(z["dates"])
    cs = sorted({str(c) for c, d in zip(z["codes"], z["dates"]) if d == last})
    return cs[:limit] if limit else cs


def build_row(code, o1, o2, o3):
    ask = [_num(o1.get(f"askp{i}")) for i in range(1, 11)]
    bid = [_num(o1.get(f"bidp{i}")) for i in range(1, 11)]
    arq = [_num(o1.get(f"askp_rsqn{i}")) for i in range(1, 11)]
    brq = [_num(o1.get(f"bidp_rsqn{i}")) for i in range(1, 11)]
    a1, b1 = (arq[0] or 0.0), (brq[0] or 0.0)
    ta = _num(o1.get("total_askp_rsqn")) or sum(x or 0.0 for x in arq)
    tb = _num(o1.get("total_bidp_rsqn")) or sum(x or 0.0 for x in brq)
    p1, p2 = ask[0], bid[0]
    return {
        "code": code,
        "price": p1,
        "askp": ask, "bidp": bid, "askp_rsqn": arq, "bidp_rsqn": brq,
        "total_askp_rsqn": ta, "total_bidp_rsqn": tb,
        "ntby_aspr_rsqn": _num(o1.get("ntby_aspr_rsqn")),
        "antc_cnpr": _num(o2.get("antc_cnpr")), "antc_vol": _num(o2.get("antc_vol")),
        "cur_prc": _num(o3.get("stck_prpr")), "day_chg_pct": _num(o3.get("prdy_ctrt")),
        "acml_vol": _num(o3.get("acml_vol")),
        "loan_rmnd_rate": _num(o3.get("whol_loan_rmnd_rate")),
        "frgn_hldn_qty": _num(o3.get("frgn_hldn_qty")),
        "pgtr_ntby_qty": _num(o3.get("pgtr_ntby_qty")),
        "mkt_cap_eok": _num(o3.get("hts_avls")),
        "obi1": (b1 - a1) / (b1 + a1) if (a1 + b1) > 0 else None,
        "obi10": (tb - ta) / (tb + ta) if (ta + tb) > 0 else None,
        "spread_bp": ((p1 - p2) / ((p1 + p2) / 2) * 10000.0) if p1 and p2 else None,
        "ask_depth_ratio10": (sum(x or 0.0 for x in arq) / (sum(x or 0.0 for x in brq) or 1.0)),
        "loan_foreign_prog_ok": all(k in (o3 or {}) for k in
                                    ("whol_loan_rmnd_rate", "frgn_hldn_qty", "pgtr_ntby_qty")),
    }


def one_snapshot(codes, appkey, appsecret, token, out_dir, sleep_s, force=False, workers=6,
                 price_every_min=30):
    now = datetime.now()
    if not force and not (MKTOPEN <= now.time() <= MKTCLOSE) and now.weekday() < 5:
        print("장중 아님 — 스킵(--force 로 강행)", flush=True)
        return None
    slot = now.strftime("%H:%M")
    path = os.path.join(out_dir, now.strftime("%Y-%m-%d") + ".jsonl")
    seen = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            for line in f:
                try:
                    r = json.loads(line)
                except Exception:  # noqa: BLE001
                    continue
                seen.add((r.get("slot"), r.get("code")))
    os.makedirs(out_dir, exist_ok=True)
    t0 = time.time()
    todo = [c for c in codes if (slot, c) not in seen]
    n_skip = len(codes) - len(todo)

    # 별도 콜(융자·외국인·프로그램)은 일별 성질이라 30분에 한 번만 받는다
    with_price = bool(price_every_min) and (now.minute % max(1, price_every_min) == 0)

    def fetch(code):
        try:
            _, d1 = raw_get(appkey, appsecret, token, *ASKING,
                            {"FID_COND_MRKT_DIV_CODE": "UN", "FID_INPUT_ISCD": code})
            d3 = {}
            if with_price:
                time.sleep(sleep_s)
                _, d3raw = raw_get(appkey, appsecret, token, *PRICE,
                                   {"FID_COND_MRKT_DIV_CODE": "UN", "FID_INPUT_ISCD": code})
                d3 = d3raw.get("output") or {}
            if d1.get("rt_cd") != "0":
                raise K.KisError(f"asking rt_cd={d1.get('rt_cd')} {d1.get('msg1')}")
            row = build_row(code, d1.get("output1") or {}, d1.get("output2") or {}, d3)
            row.update({"ts": now.strftime("%Y-%m-%dT%H:%M:%S"), "slot": slot})
            return row, None
        except Exception as e:  # noqa: BLE001
            return None, f"{type(e).__name__}: {str(e)[:60]}"

    n_ok = n_err = 0
    errs = {}
    with open(path, "a", encoding="utf-8") as f:
        if workers and workers > 1 and len(todo) > 1:
            from concurrent.futures import ThreadPoolExecutor
            with ThreadPoolExecutor(max_workers=workers) as ex:
                for row, err in ex.map(fetch, todo):
                    if row is not None:
                        f.write(json.dumps(row, ensure_ascii=False) + "\n")
                        n_ok += 1
                    else:
                        n_err += 1
                        errs[err] = errs.get(err, 0) + 1
        else:
            for code in todo:
                row, err = fetch(code)
                if row is not None:
                    f.write(json.dumps(row, ensure_ascii=False) + "\n")
                    n_ok += 1
                else:
                    n_err += 1
                    errs[err] = errs.get(err, 0) + 1
        f.flush()
    summary = {"ts": now.strftime("%Y-%m-%dT%H:%M:%S%z"), "slot": slot, "n_codes": len(codes),
               "n_ok": n_ok, "n_err": n_err, "n_skip": n_skip,
               "elapsed_sec": round(time.time() - t0, 1),
               "rows_per_call_sec": round(n_ok / max(1e-9, time.time() - t0), 2),
               "file": path, "errors": errs}
    print(json.dumps(summary, ensure_ascii=False)[:400], flush=True)
    return summary


def main():
    ap = argparse.ArgumentParser(description="KIS 장중 미시구조(호가) 스냅샷 수집기 — 파일 적재")
    ap.add_argument("--panel", default="/app/app/models/wf/panel_prod200_d25p200_1203c.npz")
    ap.add_argument("--codes", default=None, help="쉼표구분 종목코드(지정 시 패널 무시)")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--out-dir", default="data/micro")
    ap.add_argument("--json-out", default="data/reports/micro_snapshot_summary.json")
    ap.add_argument("--sleep", type=float, default=0.06, help="콜 간 간격(초) — KIS 20req/s 한도")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--loop", action="store_true")
    ap.add_argument("--interval-min", type=float, default=10.0)
    ap.add_argument("--price-every-min", type=int, default=30,
                    help="융자·외국인·프로그램 콜 주기(분, 0=끔) — net_guard 3s/콜 예산 때문에 기본 30")
    ap.add_argument("--workers", type=int, default=6, help="동시 요청 수(1=순차)")
    ap.add_argument("--force", action="store_true", help="장외에도 1회 실행(검증용)")
    a = ap.parse_args()

    env = K.load_env()
    appkey, appsecret = env.get("KIS_APP_KEY", ""), env.get("KIS_APP_SECRET", "")
    if not (appkey and appsecret):
        print("KIS_APP_KEY/KIS_APP_SECRET 미설정", flush=True)
        return 2
    token = K.get_token(appkey, appsecret, BASE)
    codes = universe_codes(a.panel, a.limit, a.codes)
    print(f"유니버스 {len(codes)}종목 · 패널 {a.panel}", flush=True)

    if a.once:
        s = one_snapshot(codes, appkey, appsecret, token, a.out_dir, a.sleep, a.force, a.workers,
                         a.price_every_min)
        if s:
            os.makedirs(os.path.dirname(a.json_out), exist_ok=True)
            with open(a.json_out, "w", encoding="utf-8") as f:
                json.dump(s, f, ensure_ascii=False, indent=1)
            print("saved", a.json_out, flush=True)
        return 0 if s else 3

    worst = 0
    while True:
        s = one_snapshot(codes, appkey, appsecret, token, a.out_dir, a.sleep, a.force, a.workers,
                         a.price_every_min)
        if s:
            worst = max(worst, s["n_err"])
            os.makedirs(os.path.dirname(a.json_out), exist_ok=True)
            with open(a.json_out, "w", encoding="utf-8") as f:
                json.dump(s, f, ensure_ascii=False, indent=1)
        time.sleep(max(5.0, a.interval_min * 60))
    return worst


if __name__ == "__main__":
    sys.exit(main())
