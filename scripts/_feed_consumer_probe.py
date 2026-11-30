#!/usr/bin/env python3
"""오프라인 증명(읽기 전용) — 라이브 소비자(트레이더 루프)가 만드는 후보 평가 경로.

대상: MT189(단타 소비 배선) · MT70(swing R1 문턱) · MT190(결론문 ↔ 측정 정합).

왜 고쳤나(2026-11-30, MT190):
  이 스크립트의 §5 '결론'은 측정값을 읽지 않는 하드코딩 문자열이었다. 같은 실행의 §4 는
  swing top10avg 0.5461 < 0.58 → BLOCK 인데 §5 는 'MT70 PASS', §5 는 'daytrading 평가 0' 이라
  하지만 라이브 저널은 2026-11-30 하루 daytrading 8,452건을 평가했다. 즉 판정 도구가
  자기 측정과 반대로 말해 왔다. 원인은 둘:
    ① 결론문이 측정 dict 가 아니라 상수였다.
    ② TREPO 기본값이 옛 미러(/mnt/c/Users/jhshi/analyist_dd/trader-agent = junction, 실코드 아님)라
       라이브 설정(config_live.json screeners=['daytrading'])과 저널을 아예 안 읽었다.
  수리: 라이브 레포 기본값 + 저널/설정 실측 + 결론문을 측정 dict 에서 생성 + 생성된 문장을
  다시 파싱해 측정과 대조(prose_mismatch>0 이면 rc=1). 요약 JSON 은 구동기 파서가 판정에 쓴다.

호출(호스트 python3 — 도커·실주문 호출 없음, 순수 파일/읽기전용 sqlite):
    python3 scripts/_feed_consumer_probe.py --json-out data/reports/feed_consumer_probe.json
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sqlite3

PROJ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LIVE_TREPO = "/mnt/c/Users/jhshi/trader-agent"
MIRROR_TREPO = "/mnt/c/Users/jhshi/analyist_dd/trader-agent"
FEED = os.path.join(PROJ, "data", "feed", "screener_latest.json")
OUT_TXT = os.path.join(PROJ, "data", "reports", "feed_consumer_probe_20261007.txt")
OUT_JSON = os.path.join(PROJ, "data", "reports", "feed_consumer_probe.json")
SWING_THRESHOLD = 0.58

LINES: list[str] = []


def say(s: str = "") -> None:
    print(s)
    LINES.append(s)


def _read(path, start=1, end=None):
    """1-indexed 라인 범위 읽기. 실패는 None."""
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            rows = f.read().splitlines()
    except OSError:
        return None
    return rows[start - 1:(end or len(rows))]


def _grep(path, pattern, limit=6):
    rows = _read(path)
    if rows is None:
        return []
    rx = re.compile(pattern)
    return [(i + 1, r) for i, r in enumerate(rows) if rx.search(r)][:limit]


def resolve_repo() -> tuple:
    """라이브 레포를 고른다 — env > 라이브 기본 > 옛 미러(경고)."""
    env = (os.environ.get("TRADER_AGENT_REPO") or "").strip()
    if env:
        return env, "env:TRADER_AGENT_REPO"
    if os.path.isdir(LIVE_TREPO):
        return LIVE_TREPO, "default_live"
    return MIRROR_TREPO, "fallback_mirror(⚠ 라이브 아님)"


def read_journal(trepo: str) -> dict:
    """저널 decisions 를 읽기전용으로 집계 — '엔진이 실제로 평가했는가'의 유일한 실측."""
    path = os.path.join(trepo, "journal", "trade_journal.sqlite3")
    out = {"journal_path": path, "available": False}
    if not os.path.exists(path):
        return out
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        cur = con.cursor()
        latest = cur.execute("select max(substr(ts,1,10)) from decisions").fetchone()[0]
        rows = cur.execute(
            "select screener, count(*) from decisions where substr(ts,1,10)=? group by 1", (latest,)
        ).fetchall()
        con.close()
    except Exception as e:                                   # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"
        return out
    out.update({
        "available": True,
        "latest_date": latest,
        "by_screener": {str(k): int(v) for k, v in rows},
    })
    return out


def read_live_config(trepo: str) -> dict:
    """라이브 실행 설정(스크리너 목록) — 코드 기본값과 실제 실행값은 다르다."""
    out = {"config_live_screeners": None, "runner_default_screeners": None, "launch_config_arg": None}
    cfg_path = os.path.join(trepo, "config_live.json")
    try:
        with open(cfg_path, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        out["config_live_error"] = f"{type(e).__name__}: {e}"
        cfg = {}
    sc = cfg.get("screeners")
    if isinstance(sc, list):
        out["config_live_screeners"] = [str(x) for x in sc]
    hits = _grep(os.path.join(trepo, "runner", "config.py"),
                 r"screeners: List\[str\] = field\(default_factory", limit=1)
    if hits:
        m = re.search(r"default_factory=lambda:\s*\[([^\]]*)\]", hits[0][1])
        if m:
            out["runner_default_screeners"] = [x.strip().strip("'\"") for x in m.group(1).split(",") if x.strip()]
    bat = _grep(os.path.join(trepo, "loop_start_bg.bat"), r"run_market_loop\.py.*--config\s+(\S+)", limit=1)
    if bat:
        m = re.search(r"--config\s+(\S+)", bat[0][1])
        if m:
            out["launch_config_arg"] = m.group(1).strip('"')
    return out


def build_conclusions(m: dict) -> list:
    """결론문을 측정값에서 생성한다(상수 금지). 각 줄은 audit_prose 가 다시 파싱한다."""
    c = []
    c.append(f"  · 피드: generated_at={m['feed_generated_at']} · daytrading n={m['feed_n'].get('daytrading')}"
             f" · swing n={m['feed_n'].get('swing')} (data/feed/screener_latest.json)")
    c.append(f"  · MT70: swing R1 top10avg={m['swing_avg']:.4f} vs {SWING_THRESHOLD} → {m['swing_verdict']}.")
    jd = m["journal_daytrading_today"]
    if m["journal_available"]:
        if jd and jd > 0:
            c.append(f"  · MT189: 소비자 평가 확인 — 저널 {m['journal_latest_date']} daytrading {jd}건"
                     f"(screener 분포 {m['journal_by_screener']}). 이전 '미평가' 서술은 측정과 반대다.")
        else:
            c.append(f"  · MT189: 결함 — 저널 {m['journal_latest_date']} daytrading 0건(전체 {m['journal_by_screener']})."
                     f" 평가 0건 → 라이브 screeners={m['config_live_screeners']} 경로를 점검하라.")
    else:
        c.append(f"  · MT189: 판정불가 — 저널 접근 실패({m.get('journal_error') or 'not found'}).")
    if m["config_live_screeners"]:
        c.append(f"  · 실행 설정: config_live.json screeners={m['config_live_screeners']}"
                 f" (runner/config.py 기본 {m['runner_default_screeners']}, 런처 인자 --config {m['launch_config_arg']})")
    return c


def audit_prose(lines: list, m: dict) -> list:
    """생성된 결론문을 다시 파싱해 측정과 대조한다 — '자기신고'를 신뢰하지 않는다."""
    bad = []
    text = "\n".join(lines)
    m_sw = re.search(r"swing R1 top10avg=([\d.]+) vs [\d.]+ → (PASS|BLOCK)", text)
    if not m_sw:
        bad.append("swing 결론문 파싱 실패")
    else:
        if m_sw.group(2) != m["swing_verdict"]:
            bad.append(f"swing 판정문 {m_sw.group(2)} ≠ 측정 {m['swing_verdict']}")
        if abs(float(m_sw.group(1)) - m["swing_avg"]) > 5e-4:
            bad.append(f"swing 수치문 {m_sw.group(1)} ≠ 측정 {m['swing_avg']:.4f}")
    m_dt = re.search(r"daytrading (\d+)건", text)
    if m["journal_available"]:
        if not m_dt and jd_line_missing(text):
            bad.append("daytrading 수치 없이 문장 생성")
        elif m_dt and int(m_dt.group(1)) != (m["journal_daytrading_today"] or 0):
            bad.append(f"daytrading 수치문 {m_dt.group(1)} ≠ 측정 {m['journal_daytrading_today']}")
    if re.search(r"(평가\s*0건|평가하지\s*않는다)", text) and (m["journal_daytrading_today"] or 0) > 0:
        bad.append(f"'미평가' 문장인데 저널 daytrading {m['journal_daytrading_today']}건")
    return bad


def jd_line_missing(text: str) -> bool:
    """저널은 있는데 daytrading 결론 줄 자체가 없는 경우를 잡는다."""
    return "MT189" not in text


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--json-out", default=OUT_JSON)
    ap.add_argument("--selftest", action="store_true", help="불일치 검출기 자체검증(상수 결론문이 잡히는가)")
    args = ap.parse_args(argv)

    trepo, tsrc = resolve_repo()
    say("# MT189 단타 소비 배선 · MT70 swing R1 문턱 — 오프라인 증명 (읽기 전용)")
    say(f"# 생성: {os.popen('date -Is').read().strip()}  · 엔진 = quant-model-engineer")
    say(f"# 레포(엔지니어) = {PROJ}")
    say(f"# 레포(트레이더 소비자) = {trepo}  [{tsrc}]")

    say("\n## 1. 피드 측 — 후보가 발행되는가 (data/feed/screener_latest.json)")
    try:
        feed = json.load(open(FEED, encoding="utf-8"))
    except Exception as e:                                   # noqa: BLE001
        say(f"  [FAIL] 피드 읽기 실패: {type(e).__name__}: {e}")
        return _finish(1, {"error": f"피드 읽기 실패: {e}"}, args.json_out)
    say(f"  generated_at = {feed.get('generated_at')} · source = {feed.get('source')}")
    cands = feed.get("candidates") or {}
    feed_n, feed_top10 = {}, {}
    for name in ("close", "swing", "daytrading"):
        blk = cands.get(name) or {}
        items = blk.get("items") or []
        feed_n[name] = len(items)
        if not items:
            say(f"  · {name:<10} 0건")
            continue
        sc = sorted((float(x["score"]) for x in items if x.get("score") is not None), reverse=True)
        feed_top10[name] = sum(sc[:10]) / 10.0
        kinds = sorted({str(x.get("score_kind")) for x in items})
        say(f"  · {name:<10} n={len(items):<3} score_kind={kinds} top10avg={feed_top10[name]:.4f} "
            f"(min {min(sc):.2f} max {max(sc):.2f}) signal_date={sorted({str(x.get('signal_date')) for x in items})}")

    say("\n## 2. 소비자 체인 — 실제 실행 설정 (라이브 트레이더 레포)")
    live = read_live_config(trepo)
    say(f"  config_live.json screeners = {live['config_live_screeners']}   ← 런처가 --config 로 넘기는 실행값")
    say(f"  runner/config.py 기본 screeners = {live['runner_default_screeners']}   ← 코드 기본값(실행 시 덮임)")
    say(f"  loop_start_bg.bat --config 인자 = {live['launch_config_arg']}")
    for rel, pat in (("trader_core/engine.py", r"for screener in self\.config\.screener_names"),
                     ("runner/config.py", r"if name == \"screeners\"")):
        for ln, text in _grep(os.path.join(trepo, rel), pat, limit=2):
            say(f"  {rel}:{ln}: {text.strip()}")

    say("\n## 3. 저널 실측 — 최근 거래일 screener 별 결정 건수 (읽기전용 sqlite)")
    j = read_journal(trepo)
    if j["available"]:
        say(f"  journal = {j['journal_path']} · 최근일 = {j['latest_date']} · {j['by_screener']}")
    else:
        say(f"  [WARN] 저널 없음/접근실패: {j.get('error') or j['journal_path']}")

    say("\n## 4. R1 문턱 대조 — 피드 kind 별 현재값")
    say(f"  swing     : kind=calibrated_prob · 문턱 r1_min_avg_prob['swing']={SWING_THRESHOLD}")
    sw = (cands.get("swing") or {}).get("items") or []
    if sw:
        sc = sorted((float(x["score"]) for x in sw), reverse=True)
        avg = sum(sc[:10]) / 10 / 100.0
        verdict = "PASS" if avg >= SWING_THRESHOLD else "BLOCK"
        say(f"  → swing top10 avg prob {avg:.4f} vs {SWING_THRESHOLD} → "
            f"{'PASS(문턱 위)' if verdict == 'PASS' else 'BLOCK(문턱 아래)'}   [MT70 현행 실측]")
    else:
        avg, verdict = float("nan"), "판정불가"
        say("  → swing 후보 0건 — 문턱 판정 불가")
    if feed_top10.get("daytrading") is not None:
        say(f"  → daytrading top10avg={feed_top10['daytrading']:.4f} (score_kind=composite → R1 미적용)")

    meas = {
        "feed_generated_at": feed.get("generated_at"),
        "feed_n": feed_n,
        "swing_avg": avg,
        "swing_verdict": verdict,
        "journal_available": j["available"],
        "journal_error": j.get("error"),
        "journal_latest_date": j.get("latest_date"),
        "journal_by_screener": j.get("by_screener") or {},
        "journal_daytrading_today": (j.get("by_screener") or {}).get("daytrading", 0) if j["available"] else None,
        "config_live_screeners": live["config_live_screeners"],
        "runner_default_screeners": live["runner_default_screeners"],
        "launch_config_arg": live["launch_config_arg"],
        "trader_repo": trepo,
        "trader_repo_source": tsrc,
    }
    say("\n## 5. 결론 (측정값에서 생성 — 하드코딩 금지)")
    concl = build_conclusions(meas)
    for line in concl:
        say(line)

    bad = audit_prose(concl, meas)
    if args.selftest:
        fake = ["  · MT70: swing R1 top10avg=0.5461 vs 0.58 → PASS."]
        fake_bad = audit_prose(fake, {**meas, "swing_avg": 0.5461, "swing_verdict": "BLOCK",
                                      "journal_available": False, "journal_daytrading_today": 0})
        fake2 = ["  · MT70: swing R1 top10avg=0.5461 vs 0.58 → BLOCK.",
                 "  · MT189: daytrading 평가하지 않는다(평가 0건)."]
        fake2_bad = audit_prose(fake2, {**meas, "swing_avg": 0.5461, "swing_verdict": "BLOCK",
                                        "journal_available": True, "journal_daytrading_today": 8452})
        ok = bool(fake_bad) and bool(fake2_bad)
        say(f"\n[selftest] 상수 결론문 검출 = {'PASS' if ok else 'FAIL'} "
            f"(swing {fake_bad} · daytrading {fake2_bad})")
        if not ok:
            bad.append("selftest: 불일치 검출기 무력")

    say("\n## 6. 수리 사양(참고 — 트레이더 소유 변경은 승인 대상)")
    say(f"  · 현재 실행값 screeners={live['config_live_screeners']} · 저널 daytrading 건수는 §3 실측 참조.")
    say("  · R1 문턱을 daytrading 에도 걸려면 runner/config.py r1_min_avg_score/r1_min_avg_prob 에 키 추가(트레이더 소유).")

    meas["prose_mismatch"] = len(bad)
    meas["mismatches"] = bad
    rc = 0 if not bad else 1
    if bad:
        say(f"\n[DEFECT] 결론문↔측정 불일치 {len(bad)}건 → rc=1")
        for b in bad:
            say(f"  - {b}")
    else:
        say("\n[OK] 결론문 ↔ 측정 정합 (prose_mismatch=0)")
    return _finish(rc, meas, args.json_out)


def _finish(rc: int, meas: dict, json_out: str) -> int:
    os.makedirs(os.path.dirname(OUT_TXT), exist_ok=True)
    with open(OUT_TXT, "w", encoding="utf-8") as f:
        f.write("\n".join(LINES) + "\n")
    meas = dict(meas)
    meas.setdefault("rc", rc)
    meas["generated_at"] = os.popen("date -Is").read().strip()
    try:
        os.makedirs(os.path.dirname(json_out), exist_ok=True)
        tmp = json_out + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(meas, f, ensure_ascii=False, indent=1)
        os.replace(tmp, json_out)
        print(f"\n증거 파일 → {OUT_TXT}\n요약 JSON → {json_out}")
    except OSError as e:
        print(f"\n[WARN] 요약 JSON 쓰기 실패: {e}")
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
