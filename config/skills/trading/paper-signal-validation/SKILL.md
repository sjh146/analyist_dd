---
name: paper-signal-validation
description: Use when a rare rule needs forward paper validation.
---

# paper-signal-validation (희귀 규칙을 전진 검증으로 판정)

For rules whose trigger is too rare for a backtest to converge. Scope: signal-only recording,
multi-variant exit simulation, daily journal feedback — no broker orders anywhere in the path.

Companion: `trading/trader-strategy-iteration` (iteration methodology on measured trades),
`trading/korean-market-data-apis` (data plumbing, websocket limits).

## 1. Decide first: is a backtest even possible?

Count the trigger rate before promising a verdict. Measured: a "first break of the 20-day high with
2–3× volume" rule fired on **107 of 1,443 stock-days**, and only **8** with 3× volume (0.6%).
At that rate n≥300 needs ~2 years of minute bars, and KIS minute data cannot be backfilled — so the
backtest is structurally impossible, not merely slow. Say that out loud instead of running more folds.

The answer is forward (paper) validation with a pre-committed judgment horizon:
**2 weeks / 20–40 signals → first read; 3 months / 100+ signals → promotion review.**
Put those numbers in the report so "looks good" is never the verdict.

## 2. Build the signal path separate from the order path

- Reuse the process that already receives ticks (see the websocket registration limit in
  `korean-market-data-apis` §2b); do not add a second subscriber or a second cron line.
- The recorder appends JSONL only — no order, broker, or engine import. Env flag to enable.
- Record enough to score later without re-deriving context: `ts`, `code`, `price`, `prev_high`,
  `vol_surge`, `latency_ms`, `stop_pct`, `target_pct`, `tier`.
- **Two tiers, two files.** Strict rule (new high + 2× volume + 10 min cooldown) is the official
  sample; a looser rule (1.2× + 5 min) goes to a research file tagged `tier`. Score only the official
  file — mixing tiers silently dilutes win rate.

## 3. Judge ticks, not polling cycles

A 10 s cycle buys the breakout 0.5–1 % late; that delay alone can erase the edge. Judge inside the
tick callback and keep the cost negligible (measured: 3.2 µs/tick, ~314k ticks/s), so the only
remaining latency is the network hop — log it per signal as `latency_ms`.

Pitfalls that produce wrong verdicts:

- **Baseline for the volume surge must exclude the surge window.** Averaging volume from session start
to *now* folds the spike into its own baseline, compresses the ratio to 1.x, and discards real
breakouts. Use the pre-window segment (from session start to the start of the rolling window).
- **Never encode "not yet" as `0.0`.** `last_signal_ts=0.0`, `base_ts=0.0` sentinels read as "cooldown
  active" / "no baseline" when the clock starts at t=0 (tests, replays). Use `None` and branch on
  `is None`.
- **Normalise bar time and timezone before comparing.** `HHMMSS` (`'090000'`) vs `HHMM` comparisons
  silently mix 09:00 into a 09:10 trigger and distort every measured expectancy.
- Clamp a synthetic-timestamp latency to 0 rather than emitting an absurd `latency_ms` in fixtures.

## 4. Simulate as if traded — several exit rules at once

- Entry = open of the first bar **after** the signal; deduct round-trip cost (commission + tax +
  slippage, e.g. 0.23 %); cap holding (e.g. 90 min) and mark the residual as `시간`.
- Run at least three variants and show them in one table: **V1 current**, **V2 principle-compliant**,
  **V3 live config**. Per variant: n, expectancy, win rate, target/stop/time counts.
- **Check the rule against the owner's stated principle before measuring.** A 1.2 % stop with a 1.5 %
  target is R:R 1:1.25 — if the principle says 1:3, the running rule violates it, so the
  principle-compliant variant (1.2 % / 3.6 %) must be in the same table. Otherwise the violating rule
  quietly becomes the standard.
- **Record MFE and MAE per simulated trade** (max favourable / adverse excursion within the window).
  P&L alone cannot tell entry-timing error from a too-tight stop; MFE/MAE can.
- Store per-day results as JSON (`paper_trades_<date>.json`) so the journal renderer reads numbers
  instead of recomputing them.

## 5. Feed it back into the daily journal

Add a fixed section to the daily journal: signal count (strict/near), the variant table, MFE/MAE
worst/best, the R:R note per variant, and the explicit `확인불가` item for anything the data cannot
answer (e.g. intraday foreign/institutional flow is T+1 only, so a "leading stock" principle cannot
be scored intraday). A validation loop without an `확인불가` row invents verdicts.

## 6. Verify before trusting the first live run

- Unit-test the detector (fires / no volume / no new high / cooldown / day-high persistence) and the
  recorder (append, count, tier routing).
- End-to-end with a synthetic signal against real bars: signal → simulated entry → stop/target →
  JSON → journal section rendered. Use a temp output dir so no fake row reaches the live journal, and
  delete any temp artifact before regenerating the real report.
- Report measured numbers (trigger rate, ticks/s, latency, n) and state plainly what n does **not**
  prove.
