# Paper (no-order) signal grading

When a live book's expectancy is negative and the sample is still small (~40 closed trades or fewer),
the next step is not another rule change. Turn off the **order path only**, keep producing plans at the
same rate, and grade those plans against minute bars. This separates "the rules are wrong" from
"today's tape was wrong" without spending money.

## A new entry rule too rare to backtest ships as a signal recorder, not as an order path

When a rule's trigger is strict (a 20-day-high break plus a volume surge fires on ~1–1.5 % of stock-days),
the historical minute sample is single- or low-double-digit — statistically undecidable — and no amount of
re-measuring will settle it. The move is forward validation: implement the rule as a **recorder** that
writes `(ts, code, price, the rule's own parameters)` per trigger and nothing else, then grade that file.

- **Keep it out of the order path by construction, and pin that with a test.** Put the detector in its own
  module that takes a quote dict and returns a signal dict; the recorder appends JSONL. No engine, no
  bridge/order client imports. A test that the module has no order TR / no `execute(` call site is what
  makes "주문 없음" a fact instead of a promise.
- **A polling cycle cannot capture a breakout moment — judge per tick.** With a 10 s cycle the "돌파 순간"
  entry is bought 10 s late, which on a fast name is most of the edge. Drive the judge off the WebSocket
  tick stream: one `observe(code, price, cum_volume, ts)` call per tick that updates day-high, volume rate
  and cooldown in memory and returns a signal or None. Measure the cost before shipping it — a pure-Python
  judge runs ~3 µs/tick (≈300 k ticks/s), so the remaining latency is the network, not the code; log the
  measured ms per signal so the claim is checkable later.
- **The volume baseline must be the period *before* the window, never the session average.** A surge inflates
  a session-wide average, so `recent_rate / session_avg_rate` shrinks toward 1 exactly when the signal should
  fire (measured: a real 19× burst read as 1.27× and no signal was produced). Compute the baseline from
  `(volume at window start − session-start volume) / minutes before window start`, and keep a
  `min_history_sec` guard (~180 s) — at session start the window *is* the session and no baseline exists.
- **Initialize "never happened" timestamps to `None`, not `0.0`.** Epoch-0 sentinels collide with any clock
  that starts near zero (tests, replays, monotonic clocks) and silently disable the cooldown or the baseline
  branch — the rule then never fires and every unit test that starts at `ts=0` passes for the wrong reason.
  Same for the first observation: make it an explicit `is None` baseline branch.
- **Unit-test the trigger stages, not just the happy path:** first tick baselines (no signal), burst without a
  new high (no signal), new high without volume (no signal), cooldown blocks a repeat, day-high survives a
  pullback. Seed at least one earlier tick so the baseline window exists — a test that starts at the moment of
the supposed signal is testing a state the engine will never be in.

Grading a recorder file: group rows by `(code, date)`, replay minute bars with `time >= signal time`, apply
`target` → `stop` → hold-cap in that order, subtract the measured round-trip cost, and print n / expectancy /
win rate per day plus the cumulative total. Same pitfalls as above (pre-signal bars, exit-type split, "n="
with every number).

## Enable

1. Set `dry_run=true` in the live config and commit it alone — entry window, caps and gates stay
   untouched, so the result has exactly one cause.
2. Restart the loop and confirm from the **loop's own log** that orders are actually suppressed (a
   `dry-run` / `order suppressed` line beside that cycle's plan line). A config file is not evidence.
3. Fix the pass criteria **before** the window starts and quote them to the owner (e.g. entries ≥ 4/day,
   expectancy ≥ 0, win rate ≥ 30 %, over two weeks). Criteria set afterwards are rationalisations.

## Grade

Read signals from the **decision/plan rows**, not from `trades` — with orders suppressed nothing is
written to the trade table, so a query on trades reports "0 signals" and the window looks empty.

For each plan, replay only the minute bars with `ts >= entry_ts` and apply the engine's exit rules in
the engine's own order: stop → target → trail (once armed, versus the running high-water mark) → hold
cap. First trigger wins; no trigger means exit at the hold-cap bar's close. Subtract the measured
round-trip cost (commission both sides + sell tax + measured exit slippage), not an assumed one.

Pitfalls that produce a wrong verdict:

- **Start the replay at the entry timestamp, never at the session open.** Bars from before the entry
  make pre-entry dips fire the stop, inflating the loss count and moving expectancy by whole
  percentage points.
- **Report the split by exit type** (`target` n / `stop` n / `time` n). One type owning ~90 % of the
  sample is the actual diagnosis — e.g. 9 of 11 graded as `stop` means the entry timing is the defect,
  and no target value will fix it.
- **Append to a cumulative file and quote n with the number.** A per-day read hides that the sample is
  growing and makes every threshold argument rest on one session.
- **A target that never fires is an unreachable value, not a tunable one.** If zero of ~40 trades
  reached the target, re-derive it from regime-split measurement before raising it; the mistake is to
  treat "nobody hit 8 %" as "we need 10 %".

## Grade one signal set against several exit rules at once — "매매했다고 가정" 

When the owner says to treat the recorded signals as if they had been traded, run **every candidate exit rule on the
same entries** in one pass. Same signals, same entry prices, three exit columns: the differences are then about the
exit rule and nothing else, and one day of signals answers three questions instead of one.

- Entry = the **next bar's open** after the signal's own minute (never the signal price — the signal fires intra-tick
  and the price you could have paid is the next print). Skip bars with a null high/low; `coalesce(high, close)` and
  `coalesce(low, close)` keeps price-only sources (Naver) usable and is honest as long as the journal says so.
- Run at least: the rule as configured, the **principle-compliant** variant (if the owner's discipline says R:R ≥ 1:3,
  a 1.5 %/1.2 % rule is 1:1.25 and violates it — test 1.2 %/3.6 % beside it rather than declaring the rule compliant),
  and the live config's own stop/target. Report a table of `variant | n | expectancy | win rate | target | stop | time`
  so an exit type owning the whole sample is visible (all-`stop` means entry timing, not target width).
- Record **MFE and MAE per signal** (`max high / entry − 1`, `min low / entry − 1`) beside the realised result. They
  separate "the stop was too tight" from "there was nothing there": a signal with MFE +1.0 % and MAE −2.0 % says the
  entry was late, not that the target was wrong.
- Write one JSON per day (`paper_trades_<date>.json`: signals, strict/near counts, trades, per-variant summary,
  cost, hold cap) and let the daily journal render a "모의 검증" section from it. Keep the simulation a pure function of
  (signals, minute bars, cost) so the journal never recomputes and the numbers cannot drift between the two reports.
- Score only the **strict** tier; the relaxed research tier exists to grow the sample and mixing it in dilutes the win
  rate silently. State the round-trip cost used in the file (and keep it consistent with the cost audit — an assumed
  0.23 % beside a measured 0.425 % makes every expectancy in the table optimistic).
- A negative day is a valid result: report the variants that lost and the split, and do not retune the rule from one
  session's paper sample.

## After the window

Choose knobs in this order: (1) entry filters (chase / spread / edge floor), (2) hold and exit rules,
(3) target and trail values. Entry quality dominates an intraday book — exit tuning cannot rescue
entries taken at the day's high. If the criteria fail, the honest report is that the window failed and
which gate the failures concentrated in; do not flip back to live because the wait is inconvenient.
