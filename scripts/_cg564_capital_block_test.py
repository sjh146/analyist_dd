#!/usr/bin/env python3
"""CG564 회귀: 전방 성적표에 '자본 제약(정수주) 계좌 지표'가 병기되고, 기존 money 판정은 비트 동일.

WHY(2026-11-29): 모든 머니 지표(`fillable_topk_expectancy`·money_stats)는 **분수주** 가정이었다.
자본 24.7만원·k=10 이면 슬롯 2.47만원이라 그보다 비싼 종목은 0주다 → top-k %p 는 계좌 수익률이
아니다(CG561 실측: Δ −0.10%p 과대평가). 게이트 문턱은 그대로 두고 **값을 병기**한다.

검증(전부 PASS 여야 한다):
  T1 자본 제약과 분수주가 **같은** 경우(모든 종목이 슬롯 예산 이하) 두 값이 일치한다
  T2 슬롯 예산보다 비싼 종목만 있는 날 → 0주·계좌 0%·zero_fill_dates>0·미매수 집계
  T3 수수료가 계좌 수익률에 반영된다(수수료 0 → 양수, 수수료 大 → 음수)
  T4 부분 체결(2종목 중 1종목만 살 수 있음) → 계좌 수익률 ≠ 분수주 순기대(격차가 0 이 아니다)
  T5 money_stats 는 손대지 않았다(같은 입력 → 같은 출력, 키 집합 동일)
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import forward_scorecard as fs  # noqa: E402

ok = True


def check(name, cond, info=""):
    global ok
    print(f"{'PASS' if cond else 'FAIL'} {name} {info}")
    ok = ok and cond


FB, FS_, TX = 0.0005, 0.0005, 0.002

by_date = {"2026-11-03": [(0.9, 0.0, True, 100000.0), (0.8, 0.0, True, 100000.0)]}
r1 = fs.capital_stats(by_date, 2, 1_000_000.0, FB, FS_, TX)
check("T1 filled 2", r1["mean_filled"] == 2.0, f"filled={r1['mean_filled']}")
check("T1 격차 ~0", abs(r1["frac_minus_acct_pct"]) < 1e-6,
      f"frac={r1['frac_topk_net_mean_pct']} acct={r1['acct_net_mean_pct']} gap={r1['frac_minus_acct_pct']}")
b1 = fs.capital_stats({"2026-11-03": [(0.9, 0.10, True, 100000.0), (0.8, 0.10, True, 100000.0)]},
                      2, 1_000_000.0, FB, FS_, TX)
check("T1 이익일 격차 ≤0.05", 0 < b1["frac_minus_acct_pct"] <= 0.05, f"gap={b1['frac_minus_acct_pct']}")

by_date2 = {"2026-11-03": [(0.9, 0.10, True, 90000.0)], "2026-11-04": [(0.8, -0.05, True, 120000.0)]}
r2 = fs.capital_stats(by_date2, 10, 247_000.0, FB, FS_, TX)
check("T2 계좌 0%", r2["acct_net_mean_pct"] == 0.0, f"acct={r2['acct_net_mean_pct']}")
check("T2 zero_fill_dates", r2["zero_fill_dates"] == 2, f"zf={r2['zero_fill_dates']}")
check("T2 미매수 1/일", r2["mean_unaffordable"] == 1.0, f"una={r2['mean_unaffordable']}")
check("T2 분수주는 양수", r2["frac_topk_net_mean_pct"] > 0, f"frac={r2['frac_topk_net_mean_pct']}")

d3 = {"2026-11-03": [(0.9, 0.10, True, 100000.0), (0.8, 0.10, True, 100000.0)]}
a = fs.capital_stats(d3, 2, 1_000_000.0, 0.0, 0.0, 0.0)
b = fs.capital_stats(d3, 2, 1_000_000.0, 0.10, 0.10, 0.10)
check("T3 무수수료 +10", abs(a["acct_net_mean_pct"] - 10.0) < 1e-6, f"a={a['acct_net_mean_pct']}")
check("T3 고수수료 음수", b["acct_net_mean_pct"] < 0, f"b={b['acct_net_mean_pct']}")

d4 = {"2026-11-03": [(0.9, 0.10, True, 40000.0), (0.8, 0.10, True, 80000.0)]}
r4 = fs.capital_stats(d4, 2, 100_000.0, FB, FS_, TX)
check("T4 부분체결 filled 1", r4["mean_filled"] == 1.0, f"filled={r4['mean_filled']}")
check("T4 격차 ≠ 0", abs(r4["frac_minus_acct_pct"]) > 1.0, f"gap={r4['frac_minus_acct_pct']}")

m = fs.money_stats({"2026-11-03": [(0.9, 0.10, True), (0.8, 0.02, True)]}, 1, FB + FS_ + TX)
expect = 0.10 - (FB + FS_ + TX)
check("T5 money topk", abs(m["topk_net_mean_pct"] - expect * 100.0) < 1e-6, f"{m['topk_net_mean_pct']}")
check("T5 money 키 유지", {"n_dates", "topk_net_mean_pct", "delta_mean_pct", "split_half_pct"} <= set(m))

print("전체: " + ("PASS" if ok else "FAIL"))
sys.exit(0 if ok else 1)
