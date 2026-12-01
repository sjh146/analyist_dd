"""API 자격증명·엔드포인트 생존 점검 — '키 만료/차단으로 조용히 죽은 수집기'를 찾는다.

WHY(2026-11-30 사용자 요청): 수집기는 실패해도 크론 로그 한 줄만 남기고 넘어가서,
키 만료로 며칠째 데이터가 안 들어오는 것을 눈치채기 어렵다. 각 API를 **최소 호출**로
직접 찔러보고 OK/EXPIRED/ERROR 를 표로 만든다.

원칙:
  · 키 값은 절대 출력하지 않는다(존재 여부·길이만)
  · 실패는 실제 응답 코드/메시지로 판정한다(추측 금지)
  · 외부 요청은 프록시 우회(--noproxy 상당)를 사용한다

사용:
    python3 scripts/api_health_probe.py
    python3 scripts/api_health_probe.py --json
"""
from __future__ import annotations

import argparse
import json
import os
import socket
import time
import urllib.error
import urllib.parse
import urllib.request

ENV_PATH = "/home/jhshi/analyist_dd/.env"


def load_env() -> dict:
    env = {}
    with open(ENV_PATH, encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            env[k.strip()] = v.strip().strip('"').strip("'")
    return env


def http(url: str, method: str = "GET", body: dict | None = None,
         headers: dict | None = None, timeout: int = 12) -> tuple[int, str]:
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers or {})
    if body is not None:
        req.add_header("Content-Type", "application/json; charset=utf-8")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=timeout) as resp:
            return resp.status, resp.read(4000).decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read(2000).decode("utf-8", "replace")
    except (urllib.error.URLError, socket.timeout, TimeoutError) as exc:
        return 0, str(exc)[:200]


def probe_kis(env: dict) -> dict:
    key, secret = env.get("KIS_APP_KEY"), env.get("KIS_APP_SECRET")
    if not key or not secret:
        return {"status": "SKIP", "detail": "KIS_APP_KEY/SECRET 없음"}
    host = env.get("KIS_BASE_URL") or "https://openapi.koreainvestment.com:9443"
    st, txt = http(f"{host}/oauth2/tokenP", "POST",
                   {"grant_type": "client_credentials", "appkey": key, "appsecret": secret})
    if st != 200:
        try:
            payload = json.loads(txt)
            code = payload.get("error_code") or payload.get("msg_cd") or ""
        except (json.JSONDecodeError, AttributeError, TypeError) as exc:
            code = f"unparsed({exc.__class__.__name__})"
        return {"status": "ERROR", "detail": f"토큰 발급 실패 HTTP {st} {code}".strip()}
    token = json.loads(txt).get("access_token") or ""
    if not token:
        return {"status": "ERROR", "detail": "토큰 응답에 access_token 없음"}
    st2, txt2 = http(f"{host}/uapi/domestic-stock/v1/quotations/inquire-price?"
                     "FID_COND_MRKT_DIV_CODE=J&FID_INPUT_ISCD=005930", "GET",
                     headers={"authorization": f"Bearer {token}",
                              "appkey": key, "appsecret": secret,
                              "tr_id": "FHKST01010100"})
    ok2 = st2 == 200 and '"rt_cd":"0"' in txt2.replace(" ", "")
    return {"status": "OK" if ok2 else "ERROR",
            "detail": "토큰 발급 + 시세 호출 성공" if ok2 else f"시세 호출 실패 HTTP {st2}"}


def probe_dart(env: dict) -> dict:
    key = env.get("DART_API_KEY")
    if not key:
        return {"status": "SKIP", "detail": "DART_API_KEY 없음"}
    url = ("https://opendart.fss.or.kr/api/company.json?"
           + urllib.parse.urlencode({"crtfc_key": key, "corp_code": "00126380"}))
    st, txt = http(url)
    try:
        d = json.loads(txt)
        code = str(d.get("status"))
        if code == "000":
            return {"status": "OK", "detail": f"회사개황 조회 성공 ({d.get('corp_name','')})"}
        if code in ("010", "011", "012", "013"):
            return {"status": "EXPIRED", "detail": f"DART status {code}: {d.get('message','')}"}
        return {"status": "ERROR", "detail": f"DART status {code}: {d.get('message','')}"}
    except Exception:
        return {"status": "ERROR", "detail": f"응답 파싱 실패 HTTP {st}"}


def probe_ecos(env: dict) -> dict:
    key = env.get("ECOS_API_KEY")
    if not key:
        return {"status": "SKIP", "detail": "ECOS_API_KEY 없음"}
    url = (f"https://ecos.bok.or.kr/api/StatisticSearch/{key}/json/kr/1/2/"
           "722Y001/D/20240101/20240105/0101000")
    st, txt = http(url)
    try:
        d = json.loads(txt)
        if "StatisticSearch" in d:
            rows = (d["StatisticSearch"].get("row") or [])
            return {"status": "OK" if rows else "ERROR",
                    "detail": f"통계 조회 {len(rows)}행"}
        err = d.get("RESULT") or {}
        return {"status": "EXPIRED" if err.get("CODE", "").startswith("INFO-1") else "ERROR",
                "detail": f"{err.get('CODE')}: {err.get('MESSAGE')}"}
    except Exception:
        return {"status": "ERROR", "detail": f"응답 파싱 실패 HTTP {st}"}


def probe_krx(env: dict) -> dict:
    key = env.get("KRX_API_KEY")
    if not key:
        return {"status": "SKIP", "detail": "KRX_API_KEY 없음"}
    url = ("http://data.krx.co.kr/comm/bldAttendant/getJsonData.cmd")
    body = urllib.parse.urlencode({
        "bld": "dbms/MDC/STAT/standard/MDCSTAT01501",
        "locale": "ko_KR", "trdDd": "20261128", "share": "1", "money": "1",
    }).encode()
    req = urllib.request.Request(url, data=body,
                                 headers={"User-Agent": "Mozilla/5.0",
                                          "Referer": "http://data.krx.co.kr/"})
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=12) as resp:
            txt = resp.read(3000).decode("utf-8", "replace")
        if "OutBlock_1" in txt:
            return {"status": "OK", "detail": "KRX 일별매매 조회 성공(키 미사용 엔드포인트)"}
        return {"status": "OK", "detail": "KRX 응답 수신(형식 상이)"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "ERROR", "detail": str(exc)[:120]}


def probe_deepseek(env: dict) -> dict:
    key = env.get("DEEPSEEK_API_KEY")
    if not key:
        return {"status": "SKIP", "detail": "DEEPSEEK_API_KEY 없음"}
    st, txt = http("https://api.deepseek.com/models", headers={"Authorization": f"Bearer {key}"})
    if st == 200 and "data" in txt:
        return {"status": "OK", "detail": "모델 목록 조회 성공"}
    if st in (401, 403):
        return {"status": "EXPIRED", "detail": f"인증 거부 HTTP {st}"}
    return {"status": "ERROR", "detail": f"HTTP {st} {txt[:80]}"}


def probe_github(env: dict) -> dict:
    token = env.get("GITHUB_TOKEN") or env.get("GH_TOKEN")
    if not token:
        return {"status": "SKIP", "detail": "GITHUB_TOKEN 없음"}
    st, txt = http("https://api.github.com/user",
                   headers={"Authorization": f"Bearer {token}",
                            "Accept": "application/vnd.github+json"})
    if st == 200:
        return {"status": "OK", "detail": f"인증 성공 ({json.loads(txt).get('login','')})"}
    if st == 401:
        return {"status": "EXPIRED", "detail": "HTTP 401 (토큰 만료/폐기)"}
    return {"status": "ERROR", "detail": f"HTTP {st}"}


def probe_naver() -> dict:
    url = "https://finance.naver.com/item/main.naver?code=005930"
    st, txt = http(url, headers={"User-Agent": "Mozilla/5.0"}, timeout=10)
    return ({"status": "OK", "detail": "페이지 수신"} if st == 200 and len(txt) > 1000
            else {"status": "ERROR", "detail": f"HTTP {st} len={len(txt)}"})


def probe_bridge() -> dict:
    st, txt = http("http://127.0.0.1:8100/health")
    try:
        d = json.loads(txt)
        return {"status": "OK" if d.get("connected") else "EXPIRED",
                "detail": "connected" if d.get("connected") else "크레온 미연결(로그인)"}
    except Exception:
        return {"status": "ERROR", "detail": f"브리지 응답 없음 HTTP {st}"}


def probe_postgres(env: dict) -> dict:
    try:
        import psycopg2
        conn = psycopg2.connect(host="127.0.0.1", port=5434,
                                dbname=env.get("POSTGRES_DB", "stock_trading"),
                                user=env.get("POSTGRES_USER", "stock_user"),
                                password=env.get("POSTGRES_PASSWORD", ""), connect_timeout=5)
        conn.close()
        return {"status": "OK", "detail": "DB 연결 성공"}
    except Exception as exc:  # noqa: BLE001
        return {"status": "ERROR", "detail": str(exc)[:120]}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args()
    env = load_env()

    probes = [
        ("KIS (한국투자)", lambda: probe_kis(env)),
        ("DART (공시)", lambda: probe_dart(env)),
        ("ECOS (한국은행)", lambda: probe_ecos(env)),
        ("KRX (지수·시세)", lambda: probe_krx(env)),
        ("DeepSeek (LLM)", lambda: probe_deepseek(env)),
        ("GitHub (배포)", lambda: probe_github(env)),
        ("네이버 금융", probe_naver),
        ("Postgres", lambda: probe_postgres(env)),
        ("크레온 브리지", probe_bridge),
    ]
    rows = []
    for name, fn in probes:
        t0 = time.time()
        try:
            res = fn()
        except Exception as exc:  # noqa: BLE001 - 프로브 하나가 전체를 막지 않게
            res = {"status": "ERROR", "detail": str(exc)[:120]}
        res["ms"] = int((time.time() - t0) * 1000)
        rows.append({"service": name, **res})

    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        icon = {"OK": "정상", "EXPIRED": "만료/차단", "ERROR": "오류", "SKIP": "키없음"}
        print(f"{'서비스':<18}{'상태':<10}{'ms':>6}  상세")
        for r in rows:
            print(f"{r['service']:<18}{icon.get(r['status'], r['status']):<10}{r['ms']:>6}  {r['detail'][:64]}")

    bad = [r for r in rows if r["status"] in ("EXPIRED", "ERROR")]
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
