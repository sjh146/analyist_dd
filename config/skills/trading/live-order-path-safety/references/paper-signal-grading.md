# Paper (no-order) signal grading

When a live book's expectancy is negative and the sample is still small (~40 closed trades or fewer),
the next step is not another rule change. Turn off the **order path only**, keep producing plans at the
same rate, and grade those plans against minute bars. This separates "the rules are wrong" from
"today's tape was wrong" without spending money.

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

## After the window

Choose knobs in this order: (1) entry filters (chase / spread / edge floor), (2) hold and exit rules,
(3) target and trail values. Entry quality dominates an intraday book — exit tuning cannot rescue
entries taken at the day's high. If the criteria fail, the honest report is that the window failed and
which gate the failures concentrated in; do not flip back to live because the wait is inconvenient.
