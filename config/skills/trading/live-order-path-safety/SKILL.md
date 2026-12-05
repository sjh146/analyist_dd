---
name: live-order-path-safety
description: Use when running live/paper orders against a real broker.
---

# live-order-path-safety

The invariants that keep an automated order path, its local bookkeeping and its risk gates
truthful when real money (or a paper account that is meant to behave like one) is involved.
Broker-agnostic: applies to any implementation of "strategy decides → order goes out → journal
records what happened → risk gates read the journal".

## 모의 → 실계좌 전환 (2026-09-28 실측)

전환은 "로그인만 바꾸면 되는 일"이 아니다. 순서를 지켜야 실주문 사고가 안 난다:

1. **루프와 그 감독을 먼저 끈다**: 루프 프로세스만 죽이면 `trader-loop-sup`(30초 워치독)이 즉시 되살린다.
   `schtasks /End` + `/Change /DISABLE` 을 **감독과 08:50 예약 작업 둘 다**에 걸어야 멈춘다.
2. **모의 저널을 은퇴시킨다**: 모의 미청산 포지션은 실계좌에 없다. 그대로 두면 동시보유 게이트가 유령을
   세어 신규 진입을 막고, 마감 대조가 '저널 보유/브로커 없음'을 반복하며, 없는 종목을 팔려는 시도가
   생긴다. `PRAGMA wal_checkpoint(TRUNCATE)` → 파일 이동 → `Journal()` 로 빈 스키마 생성
   (`tools/retire_paper_journal.py`). WAL 을 접지 않고 복사하면 그날 변경분이 사라진다.
3. **한도를 계좌 크기에 맞춰 다시 정한다**: 모의 기준 값(일 100건 · 종목당 20% · 동시 5종목)은 실계좌에서
   무제한에 가깝다. 값은 코드 기본값 + 그것을 고정하는 테스트까지 함께 고친다.
4. **사이징이 계좌 크기에서 성립하는지 계산한다**: `f* x kelly_fraction x equity` 가 1주 가격보다 작으면
   주문이 0주로 만들어져 조용히 아무것도 안 산다(53만원 계좌: 종목당 8,001원 → 10,000원 종목 0주).
   `risk.sized_qty()` 로 가격별 수량을 **실측**하고 필요하면 `kelly_fraction` 을 올린다(계좌가 커지면 되돌린다).
5. **사용자 보유 종목은 자동으로 보호되지 않는다**: 제외 목록 기능이 없으면 편입하지 않아도 R4(-3%
   일일손실) 전량청산에 포함된다. 편입/제외/매도 중 무엇을 할지 **사람에게 먼저 묻는다**.
6. 재로그인 직후 브리지는 낡은 세션을 들고 `connected:false` 로 남는다 → 감독이 3회 폴링 후
   재기동하거나 `bridge_run_admin.bat`. **계좌번호로 실계좌인지 확인**한 뒤에만 진행한다.
   **"로그인했어"는 어느 시스템인지 말하지 않는다 — 후보 표면을 한 번에 다 찍는다.** 브로커 터미널 세션(`/health`),
   루프 프로세스의 시작 시각, 오늘 피드 발행 시각, 그리고 이번에 만지작거리던 API 키(토큰 1콜)를 같은 패스에서 확인한다.
   사용자는 KIS 콘솔에 로그인했을 수도, 크레온에 로그인했을 수도 있고, 후자를 확인하지 않으면 "연결됐습니다"가 거짓이 된다.
   로그인 직후 첫 `/health` 가 **빈 응답인 것은 정상**이다(감독이 브리지를 새로 띄우는 중, 실측 10초 내 복구) —
   한 번 보고 단정하지 말고 10초 뒤 재프로브하고, 그 사이 루프가 몇 분째 `connected:false` 로 돌았는지(진입창 전에 복구됐는지)를
   같이 보고한다. 같은 콘솔 조작이 **키 재발급**을 동반했다면 구 키는 즉시 무효가 되므로(새 값이 오기 전까지 그 소스는 중단 상태),
   "로그인 확인"과 "자격증명 유효"를 별개 항목으로 보고한다.

**`dry_run` in the config is not the mode the process runs in — read the launcher's command line.** A run path
that takes `--live/--dry-run` flags resolves the flag **over** the file (`--live` ⇒ dry_run False no matter what
`config.dry_run` says), so committing `dry_run: true` changes nothing while every status line still prints the
file's value. Measured: the owner approved two weeks of paper trading, the config was committed, and the
supervisor's launcher kept passing `--live` — real orders went out at the next open and three fills were lost
money on before anyone spotted the contradiction. Verify the effective mode from the running process's own
command line (`Get-CimInstance Win32_Process | ? CommandLine -match 'run_market_loop'` / `ps -o args=`), never
from the file, and fix the launcher in the same commit as the config. When the book still holds real positions,
a full paper switch also simulates the **exits** and leaves them unmanaged: block new entries instead (set the
daily entry cap to 0, both the engine cap and the runner's R2 cap) and keep the monitor live until flat, then
switch the launcher. Say which of the two layers you changed — "모의로 전환했다" while orders still go out is the
worst report you can give.

전환 직후 확인: 스코어보드가 빈 저널에서 크래시하지 않는지, 수수료 반영(백로그 T1)이 net 기대값을
바꾸는지 — 모의 +111원/건은 `fees=0` 인 **gross** 였다.

- 상세: `references/invariants.md` — The invariants

## Strategy-scoped limits (per-path slots) and the feed contract behind them

- **A gate is only as strong as the age bound on the artifact it reads.** A new entry gate (regime,
  volatility, exposure) that reads a **published artifact** is bypassed by any payload that is still
  inside the consumer's freshness window: with a 24 h feed-max-age, a payload published at 14:05 yesterday
  is still "fresh" at 09:05 today, so the gate never sees today's state and the first session after the
  change trades exactly as before — while the log says the gate is enabled. When adding a gate, set the
  artifact's max age **shorter than the gap between two publishes** (8 h against a 08:35 pre-open publish
  leaves 30 min of slack at 09:05) and verify the bound by asking what the previous day's payload would
  score. Change the test that pins the default in the same commit and say it was an intended default change.
- **A regime gate needs three explicit behaviours, and the third is the one that gets forgotten.**
  (1) Compute the state into a small JSON with an `asof` date, `state`, and a human `reason` string;
  (2) refresh it **inside the same wrapper, immediately before the producer runs** — a gate that only
  accepts today/previous-trading-day `asof` fails open the moment the refresh step is missing, which is
  silent; (3) on block, emit **zero candidates plus the reason in the payload/log**, never a quiet empty
  list — "후보 없음" and "regime_off: <index> close<ma20" must be distinguishable in the log, otherwise an
  empty day is indistinguishable from a broken producer. Fail-open is right for `unknown`/missing/stale
  state (keep trading on the old behaviour, warn once), fail-closed is right for a fresh `risk_off`.
  Prove both directions before shipping: forced `risk_off` ⇒ 0 items + reason line, and the gate disabled
  (or `risk_on`) ⇒ the normal candidate count, so an over-blocking gate cannot masquerade as a quiet market.
- **A gate that reads a local artifact is inert wherever that artifact is invisible — and fail-open makes
  it silent.** The same producer run from a bind-mounted script directory inside a container saw no
  `data/state/market_regime.json` (only `scripts/` was mounted), so the regime gate read `None`, passed,
  and produced 20 candidates on a day the host run correctly produced zero. Diagnose by diffing **both
  paths on the same day**: `md5sum` of the producer inside and outside (same code ⇒ the input is the
  suspect) plus `docker exec <c> test -f <gate-input>`. Fix the data mount, then re-run the producer's
  own dry-run and require the **block reason string** in its output — a visible file is not evidence the
  gate fired. Keep a per-run visibility check in the wrapper (loud WARN instead of a silent fail-open) and
  pin the policy with a test that fails if the call starts passing `--regime-block off` or the compose
  mount disappears, so a later autonomous tick cannot quietly re-open the path.
- **Verify the upstream actually publishes candidates for a path before opening capacity for it.** A consumer
  that already lists a strategy in its screener set still trades nothing if the feed never carries that key:
  measured, the published payload had two keys while the consumer's config already included the third path, and
  its own decision rows for that path were zero across every session. Widen the limit and the day still produces
  nothing — with no evidence to validate the wiring against. Order: (1) read the published payload's keys,
  (2) count the consumer's own decision/order rows **per strategy** (a per-strategy count of 0 in the consumer's
  journal is the measurement; the config file is not), (3) only then touch the caps. When the producer *has* a
  screener for that path but no publication step, publishing is the fix — adding slots is not.
- **A per-strategy cap cannot read broker positions.** Broker holdings carry no strategy attribution, so
  "3 of this path / 2 of that one" is countable only from the local journal rows (its strategy column, using the
  journal's own filtered query when it has one — a hand-rolled group-by over all open rows is unnecessary).
  Keep the global cap and the per-strategy caps as **two separate checks**, let a strategy without a configured
  slot fall back to the global cap (so an untouched path keeps exactly its old admission range), and **fail
  closed** when the journal cannot be read — if you cannot count the slots you cannot promise the ceiling, and
  an unreadable count must not read as "free".
- **Declare the exposure arithmetic before raising a code count.** Codes-per-strategy and total exposure are
  different ceilings: with a total-cost-basis cap of 30% of equity at ~10% per position, "3 of one + 2 of another"
  is 50% and does not fit — the extra slot exists only if per-position size drops (~6% at five names). Tell the
  owner which of the two they are choosing (more names at smaller size, vs more exposure); raising the code count
  alone silently changes per-name size, raising exposure alone changes risk. Changing the code count also means
  changing the equal-weight denominator (`max_position_pct = 1/N`) and the sizing/slot tests **in the same commit**:
  the suite pins the old fraction and a bare cap change turns it red with no behaviour change, which then reads
  like a regression. Compute both from the live caps and
  say the numbers instead of implementing the larger one quietly. Read those caps out of the file on
 every pass — the owner retunes them, and a copy carried in a skill or runbook goes stale (a doc
 claiming "20 % per stock, 10 concurrent codes" coexisted with a live config of 1/3 per stock and 3
 codes, which changes both the sizing decision and whether an order counts as a breach).
 **The live config has more than one writer.** Another agent session can commit a risk cut into it
 mid-session, and its message may cite an owner approval you were not part of (measured: a 5-entry
 config became 2 entries / 30 % exposure / 2 slots between two of your own reads, justified by a
 measured −1,212 KRW per-trade expectancy). Before writing caps back, run
 `git log --oneline -5 -- <config>` and diff; if the newer commit is a documented risk reduction, do
 not silently revert it — restate both value sets and ask, and offer the middle option that keeps the
 cut but relaxes only the filter that would starve data collection (a high entry-edge floor is the
 usual one: it cuts candidate count to a third while doing nothing for per-trade risk). Restoring
 your own older numbers over another session's approved cut is a money decision, not a merge.
- **Prove an untouched live path is untouched, byte for byte.** When a change to a shared producer must not
  disturb a strategy that is already trading: back the published artifact up, regenerate with the change, and
  compare each pre-existing key's **parsed value for deep equality** (not "looks the same"):
  `cp feed.json /tmp/before` → run the producer → compare `before[k] == after[k]` for every old key, dict-diffing
  on mismatch. Report that comparison as the evidence; a new key beside identical old keys is the shape that lets
  a feed change ship mid-session without stopping the running strategies.
- **A candidate's "today" is only as fresh as its own last bar — date the signal and gate the bar's age.**
  A producer that stamps `signal_date` as the reference trading date while reading a stock's *last available*
  bar will publish months-old prices as today's signal, and every consumer-side freshness check passes because
  the payload is new (measured: three names whose data ended in Jan–Aug were published as same-day candidates).
  Two guards, both at the producer: (1) the stamp is the **reference trade date**, not the stock's own last row;
  (2) drop candidates whose last bar is older than N days (e.g. 5) from the reference date and log the count
  plus the codes. Otherwise the trader fills at a stale price that no risk gate can detect.
- **A published artefact is delivered only if a scheduled step pushes it to the repo the consumer pulls.**
  The feed can exist locally with the right counts while the remote branch still carries yesterday's — or only
  a code release (measured: local publish succeeded, remote head was a code commit from the previous night, and
  the publish lived behind a CI path nobody exercised). So: (1) clone/symlink the *consumer's* repo and add the
  publish call to the scheduler's own wrapper, not only to CI; (2) open the wrapper — a trailing `exec` of the
  first step silently makes later steps unreachable; (3) verify from the **remote**: `git fetch` then
  `git log origin/<branch> -1` plus the artefact's `sha256sum`, and hand the consumer that exact hash+size to
  compare. A code repo is usually the wrong target for data — check `git ls-files <data path>` before telling the
  owner which repo to clone. If the path cannot be exercised end to end before
  the next session (no candidates, no restart yet), say so plainly and name the one remaining step plus who must
  do it — rather than reporting the feature as available.
- **A published artefact the serving process cannot read is not delivered — and the failure looks like a dead
  service, not a permission.** A feed published by a root cron lands `root:root 0600`; the server that serves it
  runs as another user, fails every read, and resets the connection (`curl` → `000`, `Invoke-WebRequest` →
  "connection closed") while the process is alive and the port is LISTENing. Judge delivery by the **consumer's
  own port** (`curl --noproxy '*' 127.0.0.1:<port>/<path>` → HTTP 200 plus a byte count), never by process liveness
  or the file's mtime, and make every publish path end with `chmod 644 <artefact>` so the next scheduled run cannot
  re-break it. Symptom to recognise: "the trader stopped getting candidates" with a healthy-looking stack.
- **A relaxed fallback ladder silently repeals the policy it was meant to soften.** A producer that tries a loose
  threshold first and only falls back to the strict one on zero results means the stated policy never applies —
  measured: a "50억 유동성" rule coexisted with a first attempt at 10억, so four candidates at 27–45억 were
  published and one was bought, while every config/comment and the audit's own threshold said 50억. Order the
  ladder **strict first**, relax only after zero results, and log the relaxation with its value
  (`band-50eok` / `band-10eok`) so the next audit can tell which rung produced the payload. Verify from the
  published artifact, not the script: print the candidate count and the **minimum** traded value, and require
  0 below the policy floor before reporting the policy as active.
  **Every rung must carry a newly added filter** — a ladder with three call sites silently reverts the new policy
  when the argument reaches the first two only (measured: the no-band fallback rung rebuilt the screener without
  the new volatility bound, so the relaxed path could publish candidates the new filter was meant to exclude).
  Put the filter flags in **one shared argument variable** and pass it down every rung, then read the wrapper once
  end-to-end for call sites. When several relaxations exist, relax the newly added band **before** the money
  constraint (liquidity/size) — trading a wider candidate set is cheap, trading an illiquid one is not.
- **A producer run without its output flag is a no-op, and every gate's input must be published.** Re-running a
  screener in the foreground without its output flag (`--json-out <path>`) writes nothing: the source artifact keeps
  its old mtime and the publisher re-emits *yesterday's* candidates, so a correct patch looks like a patch that did
  not apply. Verify a producer change by the artifact, never the exit code — file mtime moved **and** the new key is
  present in the parsed payload. When one payload has two serializers (CSV rows and the feed-source JSON), the field
  must be added to both: patching only the CSV builder leaves the feed unchanged with every test green. Publish the
  number the gate itself uses (`trading_value` beside a liquidity floor) or the gate cannot be audited downstream,
  and the audit then reports a phantom violation ("all candidates below the threshold") for a payload that merely
  lacks the field.
- **A derived export is still real data: find its generator before deleting anything untracked.** An untracked
  directory (`?? data/` in `git status`) is not evidence of test residue — one held the per-day fills export the
  bookkeeping chain publishes from the journal. Grep for the writer first (`grep -rn "<dir>" tools/ scripts/`);
  if a generator exists, the files are derived-but-real: move them aside instead of `rm -rf`. If they were
  deleted, regenerate day by day with that generator and **reconcile the totals against the journal** (the journal
  is the source of truth, e.g. a day's realised P&L must reproduce), and state that a regenerated file matches in
  substance but may not be byte-identical to the original.
- **Turning a dormant strategy path on takes four gates, and the last one silently locks the path out.** In order:
  (1) the consumer's `screeners` list, (2) the per-path slot cap, (3) the per-path **capital** cap, (4) the per-path
  **entry threshold**. Then count, from the *published payload*, how many candidates actually pass gate 4 — the
  answer is not the candidate count. Measured: 20/20 swing candidates carried `edge_score` 1 while the global
  `min_edge_score` was 4, so opening slots and capital produced exactly zero entries and the log looked like a
  quiet market. A per-path threshold must be **absolute**: if the global value gets a regime bonus added
  (`+2` under `risk_off`), the effective bar rises above every candidate the path will ever see. Resolve the
  override verbatim (no bear/regime bonus, no bull relief) and keep the global rule untouched for paths that
  do not override.
- **Two independent daily entry caps exist; the effective limit is the min, so raise both or neither.** The engine
  enforces `daily_max_trades` (plus a bull-expansion bonus) while the runner enforces its own `r2_max_entries_per_day`
  (a hard entry gate evaluated before the engine). Measured live: engine 50 (+50 in `risk_on`) but runner 10, so
  the day's real ceiling was 10 and the "50–100 entries" setting never applied. When quoting a daily limit, load
  both layers (`Config.from_file` for the engine, the runner config for R2), print both numbers and state which
  one binds. Per-profile `max_entries_per_day` in the profile table is usually **not** wired to any gate — grep
  for its consumers before counting it as a cap.
  The used-count is **derived from today's journal/broker fills, not from the loop's state file**: rewriting
  `loop_state.json` → `daily.entries` leaves the ceiling exactly where it was (the gate keeps reading "entries
  today N >= max M" from the journal), so the only ways to run a same-day test window are to raise the caps for
  the test entries — and restore them immediately, reporting the deviation — or to wait for the next session.
  Prove which one you are bound by from the running process's own skip reason (`daily trade count N >= max M`
  vs `r2: entries today N >= max M`), never from the state file you edited.
- **A capital split between paths is arithmetic the config must state explicitly.** `max_invested_pct_by_screener`
  (`{path: fraction}`, sum ≤ 1) caps each path's cost basis at `equity × fraction − (journal cost of open
  positions on that path + plans already made this cycle)`, applied **after** the risk-off size scaling and as a
  `min()` with the per-stock and global caps; remaining ≤ 0 must block with a reason naming the path cap rather
  than planning a 0-share order. An empty dict must reproduce the old sizing bit-for-bit — pin that with a test
  before enabling, because the regression is silent (positions just get smaller). Also raise the *global* code cap
  to at least the sum of the per-path slots, or the global cap binds first and the split never materialises
  (`swing 2 + daytrading 3` needs `max_open_positions ≥ 5`). Verify from a loaded config object, not the JSON file:
  print each path's budget, slots and per-name size for the account's actual equity.

## Data-integrity guards (price and time)

- **An unreadable position response is not a flat book.** Any audit that diffs journal against broker must carry an
  explicit `positions_known` flag and only judge a row "missing at the broker" when `/positions` actually answered.
  On a read failure the state is `unverified` and the mismatch verdict is withheld — measured: a dropped broker link
  produced a high-severity broker↔journal mismatch every 5 minutes for a name the broker still held, burying the one
  real signal (the link was down). Apply the same rule to the daily-PnL read: report "unreadable", never 0, and let
  the flat-book conclusion come from a successful read alone.

The two inputs every risk gate depends on can lie, and neither failure raises an error by itself:

- **Price: cross-check the exit price against the broker's own mark.** A position response usually
  carries an evaluation amount, making `eval_amount / qty` a second, independent price from the same
  payload. Beyond a small tolerance, take the **worse** price for the side you hold (for a long, the
  lower one: stops still fire, take-profits do not fire early) and log the pair. Without it a
  position can sit far past its stop while the quote the monitor reads still shows a small loss, so
  no stop ever fires and the loss far exceeds what the gate was sized for. When the two disagree, do
  not assume the quote is the honest one: matrix the mark against the quote for **every** position
  (the outlier is the suspect feed) and settle it from a raw quote payload -- previous close, day
  high/low, volume -- before calling it a data bug. A name that gapped up and then closed at its low
  really is far below entry, and the arithmetic belongs in what you report.
- **Time: verify the clock externally, never let it grade itself.** Every session rule (hours, entry
  windows, day rollover, "is this after hours?") is a function of the local clock, and a skewed
  clock makes the whole model wrong while every component agrees with every other. Compare the local
  time against an external timestamp (an HTTP `Date` header is enough), cache the result, **block new
  entries** past a tolerance and **never block exits** -- refusing to sell because a clock check
  failed is worse than selling on a slightly wrong timestamp. An unreachable source is a warning
  unless fail-closed is explicitly wanted, since market data may be local and usable offline.
  Corollary for diagnosis: timestamps logged during a skew cannot tell you whether activity was in
  or out of session -- settle the clock question before drawing that conclusion. A distro/VM clock
  **freezes while the host sleeps and jumps forward on the next call that wakes it**, so a reading
  taken before the sleep still looks current hours into the session: never say "the market is
  closed" / "the book is flat" from the local `date` alone — pair it with the external header in the
  same pass, then read the loop's own last-cycle time before reporting state.
- **Retries: only the "request never went out" class may be repeated.** Retry a transport-level
  failure that the broker itself labels as re-requestable, bounded with backoff; never blanket-retry
  a real remote rejection, because that is how one order becomes two. A plain client-side **timeout**
  belongs to neither class — the request may have reached the broker and filled — so read the working
  orders and positions before reporting a failure or resubmitting (opening-minute timeouts measured as
  `order failed` while the fills were live at the broker).
- **A client timeout shorter than the batch quote latency is indistinguishable from a dead bridge, and it stops entries while
  every filter still looks healthy.** Measured: the cycle's 60-symbol quote request (single-threaded COM, sequential) took
  8–15 s while the client timeout was 5 s, so every cycle aborted; `/health` and a lone `/balance` answered in ~0.05 s the
  whole time, and `monitor heartbeat failed` / `balance fetch failed: timed out` repeated for hours while the loop's own
  pre-filter lines showed candidates dropped only by the entry window. Diagnose by timing the **actual** batch request the
  loop makes (`curl -m 40 "…/quotes?codes=<the same 60 codes>"`), never the health endpoint, and compare it to
  `request_timeout`; because the bridge is single-threaded, one slow request also blocks the fast endpoints. Fix both the
  live config value **and** the code default in the same commit (a customer PC keeps its own `config_live.json`, so a
  config-only fix never reaches it), restart, and prove it from the next cycle's own log — no `timed out` lines, candidates
  advancing past the price/spread filters, and a real fill.
- **Resolve an order timeout into a journal row instead of leaving it as "order failed".** If the fill happened
  and nothing is journaled, the position exists only at the broker: it inherits the **global** stop rather than
  the path's (measured: a daytrading entry managed at the 7% global stop instead of its 1%), drops out of the
  per-path slot and quote-set unions, and the audit reports broker-without-journal every cycle — measured as 70
  minutes of unmanaged holding on a single name. Branch four ways from a fresh broker read: held ⇒ journal a
  recovered entry priced at the broker's average, carrying the plan's own stop/tp and path attribution; working
  order only ⇒ journal it pending(working); nothing at the broker ⇒ "order not accepted"; broker unreadable ⇒
  "order result unknown". No branch may re-place the order inside the same cycle.

- 상세: `references/before-going-live.md` — Before going live

- 상세: `references/overnight-carry.md` — Overnight carry and the next open

- 상세: `references/live-path-self-audit.md` — 불변식 자동 감사 루프(브로커↔저널 불일치, 손절 미집행, 미체결 주문제존, 유동성 위반)와 일일 개선 큐 설계

- 상세: `references/paper-signal-grading.md` — 무주문(dry_run) 전환·분봉 채점 절차(진입시각 이후 봉만, 청산 유형별 분해, 사전 판정기준) + **표본이 너무 작아 백테스트가 불가능한 새 진입규칙을 '신호 기록기'(틱 단위 판정, 주문 경로 밖)로 먼저 내보내는 방법**

- 상세: `references/cost-audit.md` — 실비용 감사(fees 컬럼 0 알람 → 요율 계상 → 트리거 대비 체결 슬리피지 → 합산 재판정 → 지정가 청산 배선 계약·진입 추격 측정)

## Editing the live order path itself

- **A gate that reads the index at the open cannot see the reversal that ruins the session.** Measured: the
  pre-open index gate passed at +0.2 %, the index then rolled from its high to −1.5 % by 09:20 while three
  daytrading entries were filled into the slide, and all three lost. Any index/regime condition that justifies an
  entry must be re-evaluated **per cycle** from a fresh index read (KIS `inquire-index-price`, `FID_INPUT_ISCD`
  `0001` KOSPI / `1001` KOSDAQ), with **two** thresholds because they catch different causes — absolute day
  change (e.g. ≤ −0.3 %) and drop from the day's own open (e.g. ≤ −0.5 %). Block new entries only, never exits,
  fail open when the state is missing or older than a few minutes, and write the block reason into the same skip
  line the other gates use. Two implementation constraints learned the same day: the engine does not hold an index
  level (only `bear_guard.active`), so the value has to come from the loop or a state file it already reads; and
  intraday index bars are **not** in the DB (today's bars load at 23:00), so never source the gate from minute data
  mid-session.
- **같은 게이트를 '종목 vs 시장' 상대강도로 확장할 때는 피드의 `regime` 블록을 쓴다 — 엔진이 지수를 따로 조회할 필요가 없다.**
  피드 payload 의 `regime` 에는 이미 `kospi_change_pct`·`kosdaq_change_pct` 가 실려 오고, 러너는 같은 블록에서 `*_level` 을
  읽어 `set_index_context()` 에 넣고 있다 → 그 옆에 `set_market_change()` 한 줄을 붙이는 것이 최소 변경점이다. 게이트는
  `종목 당일등락률 − 시장등락률 ≤ 문턱(예 −0.5%p)` 일 때만 차단하고, 지수 값이 없으면 **fail-open**(사유는 기존 skip line 에),
  단타 경로에만 적용한다. 측정 근거(50거래일·4,906표본·비용 0.23% 차감): 시장 대비 약한 종목 **−0.040%/건**,
  강한 종목 **+0.408%/건** — 이득의 원천은 '약한 종목 배제'이고 '강한 종목만 매수'는 초과이득이 없었다.
  같은 측정에서 고점 0.5% 이내(추격) +0.131% < 0.5~2% +0.353% < 2%+ +0.393% 이므로 **추격 축과 상대강도 축은 별개**로 둔다.

- **Swapping the broker is an adapter job, not a rewrite — but only if the order path already talks to a thin local contract.**
  When the live loop speaks HTTP to a local bridge (`/health /balance /positions /orders /daily_pnl /quotes /subscribe
  /order /cancel`), a new broker is implemented behind that same contract and the strategy/runner code does not change.
  Say this explicitly when the owner proposes leaving a COM/HTS integration for a REST+WebSocket API: it converts an
  "architecture change" into one adapter plus a verification ladder, which is what makes the maintenance win real.
  Migrate in three gated phases, never in one cutover: (1) **shadow reads** — the new adapter serves quotes/balance/
  positions while the old broker still places orders, and you diff the two sources (price, equity, holdings) for days;
  (2) **paper orders** on the new API's paper domain, exercising place → unfilled-cancel → partial-fill → restart-recovery,
  confirming fill state from the broker's push channel rather than from the order response; (3) **minimum-size live**
  with the broker↔journal mismatch audit required to stay at zero. Keep the old adapter runnable until phase 3 has a
 clean multi-day record, because the fallback is what makes the migration reversible.
 **Check that both adapters point at the same account before planning any reconciliation.** The incumbent may be a
 different securities firm entirely (measured: the local COM adapter was Daishin/Creon while the target was Korea
 Investment/KIS), in which case balances and P&L can never agree — phase 1 compares **quotes only**, and go-live
 needs a funded account at the new broker plus an owner decision about the old one (leave it, or transfer).
 An account that answers `rt_cd=0` with equity ≈ 0 is a live-but-empty account, not a broken key: read
 `inquire-psbl-order` (`ord_psbl_cash`, `max_buy_qty`) and say the deposit needed before promising a 1-share test.
  Phase 1 ships as a package that **cannot** trade: implement only the read endpoints behind the same contract, run the
  two bridges on separate ports (old 8100 / new 8200) so the comparison hits both at once, and add a test asserting the
  route table has no order/cancel path **and** the package contains no order TR id. "We have not wired orders yet" is
  not a guarantee; a failing test is. Field mapping and the diff-tool shape: `korean-market-data-apis` →
  `references/kis-readonly-bridge.md`.
- **When the owner orders the incumbent broker deleted outright, delete it only after the new adapter covers every
  capability the loop actually calls — and make the deletion reversible.** Diff the two capability sets before touching
  files: a read-only adapter that lacks `/orders` makes the loop's own order preflight fail **closed**, so every entry is
  refused while health, balance and quotes all look perfect (measured: the replacement served quotes/balance/positions/
  daily_pnl but no `/orders`, `/order`, `/cancel`, and the loop logged "/orders preflight failed — refusing to place an
  order" every cycle). Implement the missing endpoints behind the same contract first (open-orders list, place, cancel,
  dry-run default plus an explicit env switch to send), prove them with route-level tests, and only then delete:
  `git tag <broker>-final-archive-<date>` → sweep with `grep -rn '<backend name>\|<old port>'` (code, defaults, docs,
  preflight process checks, tools) → flip the defaults (backend name, base URL, `--broker` help, config defaults) →
  update the tests that pin the old default and the preflight's process check into a `/health` probe. Expect the suite
  total to drop by the deleted package's own tests; quote that number in the report instead of implying lost coverage
  ("819 → 751, the 68 that went were the deleted package's"). And if the order path has not yet traded live, say it in
  the same breath — "removed, order path unvalidated" is a different claim from "verified working", and the tag is what
  lets the next session restore the fallback.
- **An algorithm change is not done until it has traded once in the session, as intended.** The owner's standing rule:
  "알고리즘 변경했으면 의도한 대로 잘 매매되는지 장중에 테스트해봐야 해". So every change ships with a live
  observation plan written before the restart — the concrete line to look for (order price vs the cycle quote,
  cancel of an unfilled order after N s, the gate reason naming the new filter) and the number that proves it
  (entry price within one tick of `current`, not the feed's `close_price`). A green unit suite plus a config that
  loads is evidence about the code, not about the order path. When the day's entry budget is already spent, either
  wait for the next session or declare a bounded test window (raise the cap by the number of test entries, then put
  it back) and report that deviation explicitly — never quietly exceed the owner's daily limit.

- **Adding a gate to a live engine has three invariants the tests already pin.** (1) The passing
  decision's gate list is often fixed by a test (measured: exactly six gates on a pass), so a new gate
  may append a `GateResult` **only when it blocks** — record the passing observation in a note field
  (`algo_json.edge_gate = "pass"`) instead of a gate entry. (2) Reuse the quote/position read the cycle
  already performs: gates that each fetch their own quotes inflate bridge calls per cycle, and a single
  batched quote request breaks the chunking contract the runner's pre-filter depends on (measured: one
  15-code call made the "every quote request <= 5 codes" test fail) — chunk to the same constant. (3) A
  data-dependent gate fails **open** when its input is missing (no quote ⇒ no spread/spike judgement) and
  says so in the reason, so a dead feed cannot quietly become a market judgement.
  Deploy: kill only the loop pid and let the supervisor relaunch (measured: a new child within one
  second, no manual start), then prove it from the new pid's own start banner plus the first cycle line
  (e.g. `REGIME risk_off: ... 확장 비활성`) — not from the file you edited.
- **A loop that outlives its session keeps the config it loaded at start; outside the supervisor's window
  nothing will restart it into the new file.** A watchdog that only (re)launches inside a time window
  (e.g. 08:30–15:35) leaves a live loop running after the close, idling on yesterday's thresholds — and
  because it is healthy, the next morning's start is a no-op and the changed config never takes effect.
  After any post-close config edit: confirm the supervisor's own log line reads `outside … - loop not
  started`, stop the surviving loop, and verify from the process list that no `run --loop` process remains,
  so the next session starts fresh with the file on disk. When quoting limits the same day, print them from
  a freshly loaded config object, not from the running process — the process is the stale one.
- **Locate the class that owns the call site before inserting a helper.** Inserting at the module's
  first `def` (or any positional guess) can land the method in a *different* class in the same file;
  the call site then faults and, because the new gate is fail-closed, **every entry is refused** —
  measured: one misplaced helper turned the whole suite red (44 failures) with the log reading like a
  market judgement. Grep the file for `^class`, insert inside the class that already holds the gate,
  and only believe it after the project's full suite is green.
- **A sequence-valued config field can be stringified by the config's own coercion layer, silently disabling every
  `state in cfg.states` check.** A dataclass config that rebuilds itself through `as_dict()` +
  `with_overrides()` coerces unknown-typed fields with `str(value)`, so `("risk_off",)` becomes the literal
  string `"('risk_off',)"` and membership tests fail while the value still prints in `status`. Measured: the
  conservative-mode list, the bull-expansion list and the spike-guard list were all inert for hours,
  and the only tell was a reason line reading "not risk_off" beside a state of `risk_off`.
  Fix the coercion (parse tuple/list/set and quoted or comma-joined strings back into a tuple), then
  **assert the type** in a test (`isinstance(cfg.states, tuple)` after a round-trip) and confirm the
  effective value inside the running process — never from the file you edited.
- **A gate change's deploy timing is the owner's convention — read it before touching the live copy.**
  In a session where the owner's standing rule is "no code changes while the market is open", the correct
  shape is: write the patch, tests and spec **in-session** against the repo copy, run the full suite, then
  after the close do `sync → stop → backfill/repair → start → verify from the new process id and its own
  last-cycle line`. Say explicitly in the report which step is prepared-but-not-yet-live, so a prepared
  patch is never read as an applied one. (The mid-session restart below is equally valid when the owner
  wants it — the point is to follow their convention, not yours.)
- **On a red run of the live path, revert first and redo from a written spec.** `git checkout --
  <that one file>` → re-run the suite to prove green → re-apply as a delegated change whose spec names
  the file **and the class/function** to modify. Iterating forward leaves the tree in a state the
  running loop may load; a reverted path is the only safe intermediate state.
- **Scope cleanup and reverts to explicit paths, and read back both repos.** `git checkout -- .` in a
  repo whose pipeline writes tracked state silently rewinds tens of those files to an older snapshot,
  and the working directory you are actually in may not be the one you named: a failed `cd` does not
  stop the *following* lines of a multi-line command, so a delegation can start in the previous repo
  and leave strays there. Pin the cwd on the invocation itself (`cd <abs> && pwd && ls <known file>`)
  and check `git status` in both the intended repo and the previous one after any cleanup.
- **A close row's timestamp may be the exit convention, not the fill.** A journal `exit_ts` written as
  a *future* session boundary (measured: a Thursday exit stamped `next session 09:02`) silently matches
  windowed audits that filter on that date, so an old close is reported as today's. Take exit times for
  audits from the broker's fills export, and queue a boundary-shaped or future `exit_ts` as a defect
  instead of reading it as a rounding artifact.
- **A refused entry response can still be recorded as a held position.** Rows carrying `order_no: 0`
  plus a rejection message (`거부`-class text) sit in the journal as trades that were later held and
  closed. Keep such a response `rejected`/`unknown` in the journal's own state machine: a row that
  reads as filled while the broker never accepted the order is the same defect class as a phantom fill,
  and it corrupts every downstream expectancy number.
- **One order per code per cycle, and prove it against the broker's working-order list.** The
  "already entered today" guard reads local bookkeeping, and every plan in a batch is built from one
  account snapshot taken before the batch, so a candidate list carrying the same code twice places two
  live orders while the journal records one — a broker/journal quantity mismatch that also breaches the
  per-stock cap when both fill (measured: two identical 1-share limit buys 0.5 s apart against one row).
  Deduplicate codes within the batch *and* read the broker's own working orders before each order; a
  failed preflight is fail-closed, because a missed entry is cheap and a duplicate is not. The same
  order returns by a second path — a **process restart**: a supervisor relaunch starts with an empty
  pending set and re-derives the plan, so the guard has to live in the broker read, never in local
  memory. To undo a duplicate, cancel one order rather than trading into it, and confirm from the
  working-order list (a cancel answers with an echo, not with state; the request also needs the
  instrument code beside the order id — a missing field is refused as invalid input).
- **Widening profit-taking on a market-direction hunch: verify the premise first, then make the widening conditional.**
  When the owner says "US semis rallied, our market will rise, let winners run", quote the **measured** index moves
  (prior close and the currently running session are different facts — a −10.7% prior close with a +1% live bounce is not
  "rallied") and read the regime artifact before touching exits: under `risk_off` the day's entries are zero, so a wider
  take-profit changes nothing. Say that ordering out loud instead of implementing the exit change as if it were the fix.
  Then implement the widening as a **per-profile pair of conditional knobs** (`trailing_stop_pct_up`, `tp_pct_up`) resolved at
  exit time only when the position's market is above its entry-time level — reuse the existing `market_rose_since_entry(row)`
  check (it reads `algo_json.market_index`) rather than adding a second signal — and leave base values for flat/down days.
  Keep the take-profit stored per trade in the journal (a knob change then affects new entries only) and pin both branches
  with tests: market up ⇒ wide trail/TP, market down ⇒ base values, and a position that never armed behaves as before.
  Unconditional longer holds already measured negative expectancy on this book; widening must not become the default for
  the days the premise is wrong.
- **When the owner says the fixed take-profit cut a winner, convert the TP into an armed trailing — do not just raise the
  line.** Raising `tp_pct` 3 %→5 % buys one percentage point and repeats the complaint at the next level; the shape that
  answers it is: TP becomes a far backstop (e.g. 10 %), the position arms at roughly where the old TP used to fire
  (measured setting: arm +2.5 %, trail −1 % from the peak, hold-side stop untouched at −1 %), and the exit leaves on the
  give-back rather than the level. Three things must move in the same commit: (1) the profile's `tp_pct`,
  `trailing_arm_pct`, `trailing_stop_pct` (and the `_up` variants), (2) the tests that pin the *old* fixed line — they
  encode the previous contract and will fail, so rewrite their expectations and name the new contract in the message,
  (3) the ATR widening **cap for the short-horizon path**: `trail = max(base, 0.35 × ATR%)` is right for multi-day holds
  but on a 7 %-ATR intraday name it computes ≈2.45 %, wider than that path's entire profit target — pass a cap of
  ~1.5 × base for the intraday path and keep the 6 % cap only for the others. Before switching, quote the
  counterfactual from the same trade so the owner sees the trade-off: trigger price, the broker's average fill, the
  day's high, and the trailing exit that high implies (measured: +2.96 % realised vs ≈+6.3 % under a 2.5 %/1 % trail)
  — then say plainly that fast reversals will exit lower and that the new rule is a strategy choice needing a live
  session before it is called an improvement. Changing an exit rule is never validated by a green suite.
- **A raised scoring weight can be inert against a hardcoded clamp.** Measured: a component's weight was
  raised to 40 in the weights block while the same component's clamp still capped it at 25, so the new
  weight was unreachable and the ranking never changed — while the constant printed as applied. Whenever a
  weight or a threshold moves, grep the module for a numeric bound on that same component (`min(`/`max(`,
  `clamp`, a `*_CAP` constant) and raise it in the same commit; then prove the effective value from a
  scored row (the component's contribution, not the constant). A "the tuning had no effect" impression is
  usually this, not noise.
- **A fixed-percent trail is a bug on high-ATR names; scale it and keep `arm ≥ trail`.** A 1% tick trail on
  names with 5–7% ATR exits on noise: measured, a position that peaked +1.45% closed at +0.13% and then ran to
  +2.1%. Read the candidate's ATR from the trade's own record (`algo_json.candidate.atr_pct`) and use
  `trail = max(base, 0.35 × ATR%)` capped (e.g. 6%), then set `arm = max(arm, trail)` so the wide trail cannot
  trigger below entry. Fall back to the base value when ATR is absent (fail-open) and pin both branches with tests.
- **An engine with two exit paths needs the exit change in both, and the slow one is the one that costs money.**
  The same knob is often resolved twice: a fast tick watcher and the periodic monitor each compute their own
  trail/stop from the profile. A fix applied to the tick path runs only while ticks arrive, so the slower path
  still exits on the old fixed percentage and the journal shows the old reason on exactly the positions the fix
  was meant to protect (measured: ATR scaling landed in the tick watcher alone; the monitor kept closing
  high-ATR names at the flat 0.8 % trail). Grep for every reader of the knob before declaring the change done,
  call the same helper from both, and prove it from the exit reason line of a position closed by the *slower*
  path — not from the file you edited or from the fast path's log.
- **An execution change (order type, price source) has to reach every order-placement site, and the journal says
  which one you missed.** Measured: a new limit-exit helper was wired into the periodic monitor while the tick
  watcher still built `order_type="market"` and called `execute()` directly — so the fastest and most frequent
  exit kept filling 0.2–0.6 % below its trigger (a 0.75 % stop realised −0.96 % and −1.33 %) while the report said
  the change was live. The tell is in the row itself: `algo_json.exit_order` and `algo_json.reference_price` are
  null on exits that bypassed the helper. Grep every `order_type=` / `execute(` call site before calling it done,
  route all of them through one method, and prove it from the next exit's own journal fields. A tick stop takes a
  shorter bound than a monitor exit (≈5 s vs 20 s) because it is a risk exit, and bid1 is not chosen for a better
  price (a market sell crosses to the same bid) but so the bid cannot drift in the seconds between decision and
  fill — at 1–2 shares the bid size is never the binding constraint.
- **An entry filter needs both bounds; the chase cap does not stop a falling knife.** A book whose only same-day bound
  is an upper one (`max_entry_day_change_pct` = +15%) still buys names already down 8–9% on the day — measured: an
  entry filled mid-crash several percent below the previous close and stopped out below that. Add a floor
  (`min_entry_day_change_pct`, e.g. −1%, 0 = disabled) computed from the same quote (`current − diff` is the previous
  close), scoped to the paths it should govern, fail-open when the quote carries no `diff`, and pin three cases:
  below-floor blocks with its own gate name, a mild dip passes, 0 disables. Quote the floor with the rest of the
  path's parameters — the owner reads it as strategy, not as plumbing.
- **A day-scoped risk relaxation belongs in a dated override file, not in the code defaults.** Editing
  `min_edge_score` / spread caps in place leaves the aggressive value in the repo after the day that justified
  it. Put the temporary values in a file with `valid_until` (applied only while today ≤ that date, unknown keys
  ignored) and restore the conservative defaults, with tests for today-applies / expired-ignored / unknown-key
  ignored. Restart the loop to load it, and verify from the running process's own log line (the effective
  threshold in a skip reason), not from the file you edited.
- **Relocating the live code directory moves the order path: the scheduled tasks are the dependency that goes stale.**
  A move that leaves task actions pointing at the old path produces a loop that never starts — with every config
  file, journal and log looking correct at the new location. Order: end the supervisor tasks first (a watchdog
  restarts the loop otherwise), kill any surviving python processes (a running process holds the directory and
  the move fails), move the tree, rewrite every task's `Actions.Execute`/`Arguments` (`Set-ScheduledTask`) for
  both the launcher and its supervisor, then prove it from the new path with the app's own status command
  (`run_market_loop.py status --config <cfg>`) and, if a bridge is involved, the `cwd=` line in the bridge's
  own log. While verifying, read the status header's `screeners` value too: a default-looking list means the
  status call ran without `--config` and did not load the live settings. Finish by grepping the repo for the
  old absolute path and fixing the diagnostic scripts that hardcode it.
- **시장확률·갭 같은 '상위 레짐 신호'는 게이트가 아니라 사이징·진입시각에 배선한다.** 확률을 0.5로 잘라 진입을 막으면
  측정된 이득이 사라지고(같은 모델에서 게이트 0.50은 보유보다 나빴다), 사이징 배율(예: p<0.45 ×0.5, p<0.55 ×0.75, 그 외 1.0)로
  쓰면 단조 개선이다. 배율은 **기존 사이즈 스케일러(하락장 축소) 뒤에** 적용하고 최소 1주를 보장하며, 피드에 확률이
  없으면 1.0(fail-open)으로 기존 동작을 그대로 둔다. 갭 지연은 `예상갭 ≤ 임계 && 현재시각 < 컷오프`일 때만 진입을 막고,
  막힌 이유를 스크리너별 창 차단 사유와 같은 자리에 남긴다(조용히 0건이 되면 "후보 없음"과 구분되지 않는다).
  둘 다 설정 플래그로 끌 수 있게 하고, 단위테스트는 경계값(0.44/0.50/0.70)과 컷오프 전후(09:15 vs 09:31)를 고정한다 —
  확률·갭이 없는 피드에서도 1.0·통과가 유지되는 케이스를 반드시 포함한다.
  **확률은 사이즈만이 아니라 그날의 진입 건수도 움직일 수 있다(예: p 0.45 미만 2건 → 0.65 이상 6건, 0.05 당 1건).**
  그러면 두 곳을 같이 고쳐야 한다: 엔진의 일일 상한 게이트와 러너의 R2 상한. **같은 순수 함수 하나**로 계산해 양쪽이
  그 함수를 호출하게 하고(두 곳에 식을 복사하면 반드시 어긋난다), 설정값은 그 함수의 **상한(ceiling)** 으로만 쓴다.
  폴백은 두 경우를 분리한다: **피드에 확률 블록 자체가 없으면 설정값**(구 피드·백테스트·단위테스트가 2건으로 뭉개지지 않게),
  **블록은 있는데 값이 없거나 기준일이 낡았으면 하한(가장 보수적인 값)으로 fail-closed** — 데이터가 죽은 상태에서
  상한을 열어두는 것이 더 위험하다. 블록 부재까지 하한으로 묶으면 기존 스위트가 한꺼번에 red 가 되고(진입 예산·국면
  테스트), 그 red 를 "테스트를 고칠 신호"로 오독하면 과거 실험 전체의 상한이 조용히 바뀐다. 로그에 그날의 유효 상한과 그 근거(p)를 한 줄 남기고, 경계값 표(p=0.30/0.45/0.50/0.60/0.65/0.90)와
  "확률 없음 → 설정값" 케이스를 테스트로 고정한다. 확률이 낮아진 날 건수를 2로 조이면서 사이즈까지 곱하면 노출이
  4분의 1이 되므로, 상한과 배율은 각각 따로 보고하고 승인 범위를 벗어나지 않는지 확인한다.

- **새 규칙이 오늘 아무것도 바꾸지 못하는 상황이면 재기동을 마감 후로 미뤄라 — 보유 중 재기동은 감시 공백이다.**
  일일 한도를 이미 소진했거나 진입창이 닫힌 뒤라면 새 사이징·필터·상한은 오늘 쓰이지 않으므로, 재기동의 유일한 효과는
  보유 포지션의 틱 감시가 20~30초 끊기는 것이다. 커밋·테스트는 지금 끝내고, 재기동은 장 마감 후로 미루되
  **미뤘다는 사실과 그 이유(보유 종목·소진된 한도)를 보고에 적는다** — 적지 않으면 "적용했다"는 말이 다음 세션에 잘못 전달된다.
- **폴링 간격이 트레일 무장을 결정한다 — 고점을 놓치면 보호 규칙이 발동하지 않는다.** 30초 사이클로 보유하던
  종목이 +4.83%(관측 hwm)까지 올랐지만 실제 당일 고가는 +5.9% 였고, 무장선 5.6% 를 0.06%p 차이로 못 넘어
  트레일이 발동하지 않은 채 되돌림을 다 맞았다(지수 급등일, 2026-12-03). 보유 중에는 사이클을 10초로 조이고
  (`cap_for_holdings`), 무장선 근처(±1%p)에 있으면 더 촘촘히 찍는다 — 백그라운드 사이클의 hwm 은 "관측된"
  고점이고, 지표는 "실제" 고점이라는 차이를 보고서에 명시한다.
- **장중 분봉은 DB에 없다(당일 23:00 적재) — 게이트 입력을 분봉에 의존하면 장중에는 항상 빈 값이다.**
  당일 고가를 분봉에서 계산하려던 시도는 장중에 `{}` 를 돌려주고 fail-open 으로 조용히 통과했다. 장중 판정에
  필요한 값(고가·저가·전일종가)은 브리지 `/quotes` 응답에 이미 있으므로(`high`, `low`, `diff`=전일대비,
  `current`) 그것을 쓴다. 검증도 장중에 가능한 경로(호가 1건 조회)로 한다.
- **추격 게이트는 '고가 대비' 로 판정하고, 강한 테마일 때만 문턱을 낮춘다.** 게이트는 `off_high =
  (진입가 − 당일고가)/당일고가` 로 계산하고 `off_high > −1%` 면 차단하며, 호가가 없으면 통과(fail-open)시킨다.
  측정 근거: 진입가가 당일 고점이었던 건이 4분 뒤 -1.44% 로 밀렸다. 단 이 게이트는 신고가 돌파 매매를
  전부 막으므로, 정상 국면(베어가드 비활성) + 종목 당일 +5% 이상이면 문턱을 0.3% 로 낮추는 예외를 둔다
  (`chase_relax_*`). 예외 조건은 호가의 `diff`/`current` 로 전일종가를 복원해 계산하고, 없으면 예외 없음(fail-open).
  지수 국면은 엔진의 `bear_guard.active` 로만 판단한다(지수 등락률은 엔진이 들고 있지 않다).
- **A per-cycle decision log is a disk leak, not observability.** Recording every candidate on every cycle (the natural
  way to explain a blocked entry) grows the bookkeeping DB by hundreds of MB a month while carrying almost no
  information — the same candidate, same reason, every 10 s (measured: ~8.4k rows/day, DB 45 MB, 22.9k rows older than
  a week). Log **only changes**: key the decision by `(screener, code)` in memory, write when the block reason differs
  from the last one for that key, and always write a row when a plan is actually produced (the audit trail is the
  plan, not the re-block). Prune by age as a scheduled job (e.g. 14 days) and `VACUUM` afterwards, but only with the
  loop stopped: take a copy of the DB first, then re-check `PRAGMA integrity_check` and the **trade** row count against
  the known number, and leave the trades table untouched — diagnostic rows are disposable, fills are the money record.
  Expect the dedupe to be invisible until the next session; verify it with a per-day row count query, not with the
  code you added.
- **A post-exit cooldown scoped to the whole path is a throughput ceiling that bites hardest when stops are tight.**
  Measured: a 30-minute cooldown per screener × 4 exits = roughly two hours of the session with entries closed,
  while the daily cap was 6 and only 4 filled — the day reads as "no candidates" although every filter passed.
  Diagnose from the newest `decisions.gates_json` row, not the loop log: the skip line truncates to "(+2 more)" and
  drops the code names, while the gate row carries `post_exit_cooldown` with elapsed minutes and the last exit
  timestamp. Prefer scoping the cooldown to the exited **code** (block that name, not the path) or shortening it,
  and quote the arithmetic — `exits × cooldown` versus session length — so the owner sees the cap it imposes.
- **The entry window must close before the forced-close window, with a buffer worth trading.** Extending entries up
  to the forced-flat start (entries to 15:00 against a 15:00–15:20 close) means a late fill is liquidated minutes
  later for the round-trip cost — a near-certain small loss that presents itself as "one more trade". End entries
  at least one exit-bound before the flat window (or require a minimum expected hold) and say which buffer you chose.
- **Never ship an unmeasured tightening as the fix for one bad trade — it becomes the binding constraint within the hour.**
  Measured: a spread cap cut 0.30 %→0.15 % to avoid the day's bad entries blocked 9 of 22 candidates and produced
  zero fills, forcing a same-session revert. If you do tighten on a single observation, mark it temporary in the
  commit message, state the revert condition, and re-count how many candidates pass each gate afterwards — the
  gate you just tightened is the first place to look when entries stop.
- **Record the cost at close, not only in a nightly backfill job.** A journal whose `fees` is written only by a
  reconciliation cron stays gross whenever that cron skips (bridge not connected, broker figure truncated to thousands),
  and that day's expectancy — including the sizing decision made from it — is computed on gross. Compute the round-trip
  rate inside `close_trade` (commission both sides + sell-side tax), tag the row (`fees_model: rate-2026`), and let broker
  reconciliation overwrite it when it succeeds; keep the rate constants in **one** module that the backfill tool also
  imports, so the two paths cannot drift. Two consequences to plan for in the same commit: tests that pin `pnl == gross`
  must be updated (their red is the intended contract change, not a regression), and the exit journal must carry
  `exit_order` / `reference_price` even when the caller's plan lacks them — derive them at the journal write
  (`exit_order_source: derived_from_plan`) instead of trusting every call site (measured: on the day the tick path was
  already fixed, five monitor-path exits still recorded only `rule`, so the execution audit was impossible).
- **Queue live-path defects as protected tasks, not as auto-merge candidates.** File the finding with
  its measured evidence (row, prices, timestamps) and mark it protected so the autonomous loop produces
  a proposal plus a human-review request rather than editing the order path unattended.

## Order pricing, unfilled orders and holdings outside the feed

Four defects that look like "the strategy is bad" but are order-path mechanics, measured on one live book:

- **A liquidation must only sell what the journal can attribute; an unknown holding is not yours to flatten.**
  Measured: a name the owner bought by hand sat at the broker with no journal row, so the monitor logged
  `no current quote; holding` every cycle (it could not price a position it did not own), and when the falling
  book tripped R4 (−3 % day) the liquidation sold **the whole account** at market — journaled afterwards as an
  orphan exit (`매수 행 없음`) that realised −9.7k on a 242k position the strategy never chose. Split the two sets
  before the liquidation loop: journal open positions ⇒ sell; broker positions with no journal row ⇒ **alert once
  with code/qty/avg and leave them alone**. The same asymmetry applies to every equity-threshold gate: an
  unmanaged holding moves equity and fires the risk gate while the exit path cannot price or plan it, so the
  gate's action must be "stop entries", not "flatten the account".
- **A full stop is proven from three places, not from one `.bat`.** For "자동매매 전면 중단": disable **both**
  scheduled tasks (the loop and its supervisor — the supervisor relaunches a killed loop within seconds), kill any
  surviving `run_market_loop` process, then read the broker: `/positions` and `/orders` empty plus a fresh
  `/balance`. Report the day's realised loss from the broker's own daily-PnL payload, and say which components
  stayed running (the bridge and feed serve reads and place nothing). A halt that only disabled the task leaves a
  live process; a halt that only killed the process comes back in 30 s.

- **Never price an entry from the published feed's close; use the live quote.** The candidate's `close_price`
  is the *previous session's* close. A limit at that price fills only when the market trades back through it,
  i.e. exactly on the names that are falling — measured: entries filled 3–5 min after the signal at a price the
  stock had already left, then stopped out below it. The user's own words for this are "왜 시장가보다 비싸게 사서
  싸게 파는거야": treat that as an order-pricing bug report, not a market-comment. Resolve the order price from the
  cycle's quote (`current`, falling back to `price`), keep the limit type, and re-check `stop_pct`/TP sizing with
  the same price so the gates and the order share one number.
- **On "we buy too high and sell too cheap", decompose the gap before changing any rule.** Three terms, each
  measured from the trade's own records: entry fill vs the **day's open** (chasing), exit fill vs the **trigger**
  (order type), statutory fee/tax (cost). Measured on one book: entries filled **below** the day's open on average
  (−1.06% over 14 trades — i.e. not chasing), while exits lost **0.245%** against their trigger because every exit
  was a market order. The complaint was real; the cause was the exit side plus the spread. Fix the largest term —
  changing how entries are priced when the exit is the leak makes fills worse and recovers nothing — and quote all
  three numbers in the reply so the owner can see which one moved.
- **An unfilled entry order must be cancelled on a timer, not left working all session.** A limit that misses is
  logged `FILL NOT CONFIRMED (working: nothing filled)` and, with no intraday cancel, can fill hours later at a
  price nobody chose. Cancel working buys after a short bound (order of a minute) and journal the cancel; a
  fill that arrives after the bound is a position with no plan behind it. Verify from the broker's own
  `/orders` list (`filled_qty`, `cancelable_qty`), not from the placement response.
- **Cancelling it is only half the fix — the cancelled attempt must be invisible to three independent guards.**
  An unfilled cancel leaves a journal row that is not a trade, and every downstream counter reads it as one.
  Measured: a single 74-second cancel (a) held `trade_count_today` at the daily cap, (b) set `last_exit_ts` so the
  whole path took its 30-minute post-exit cooldown, and (c) kept the path's capital budget consumed — each one
  alone blocked the rest of the session, and together they looked like "no candidates". Exclude the no-fill rows
  from **all three**: the daily count query, the last-exit read behind the cooldown, and any statistic that treats
  an exit as a learning event. The marker to filter on is the reason string the cancel writes plus the shape of the
  row (`exit_price == entry price`, `pnl == 0`); do not rely on `pnl IS NULL` alone, since a closed row is not open.
  Also reconcile the loop's **state-file counter**: it is incremented at placement and the cancel does not
  decrement it, while the effective cap is `max(state counter, broker/journal count)` — so the rollback must run
  in the same branch that cancels, or editing the counter by hand just gets re-read from the other side.
- **Filter already-entered codes before the engine plans, not after the loop skips them.** Plans built inside one
  batch consume the per-path capital budget even when the loop later drops them as duplicates, so a single
  duplicate plan starves every later candidate in the same cycle — measured: a 60,880 KRW plan for a code already
  held today left 11,448 KRW of an 73,598 KRW budget and the top-ranked candidate was refused with "path capital
  exhausted" while the book was flat. Pass the entered-today set into the planner as an exclusion and emit a
  decision carrying the reason (`already entered today`) instead of skipping silently, because the loop's skip
  reasons are the only thing the operator sees. Gate that exclusion on the same flag that governs the loop's own
  one-entry-per-code guard: with the guard disabled, re-entry is legitimate and an unconditional engine-side
  filter turns the flag into a no-op (its contract tests go red immediately — treat that as the signal you skipped
  the flag, not as a test to update).
- **The cycle's quote set must be candidates ∪ journal open codes.** Quotes are usually gathered from the current
  candidate list only; any holding that has dropped out of the feed (adopted at reconcile, or a path whose feed
  was cleared by a gate) then reads `no current quote; holding` in the monitor and **its stop can never fire**
  (measured: a name ran to −6 % against a −1 % stop while the log repeated that line every cycle). Union the open
  codes into the quote request each cycle — chunk to the same constant — and prove it by exiting an off-feed name.
- **A connectivity/check halt must gate entries only, never the exit path.** A loop that returns before its monitor
  phase while halted leaves open positions unmanaged: measured, the broker link dropped, the loop halted, and a
  position sat **5.5 h past its 90-minute max-hold** with no exit attempt because every cycle short-circuited at the
  halt check. Restructure so a halt **with open positions** still runs the monitor/liquidation path and says so in
  its reason line; keep only the non-resumable halts (daily-loss limit, kill-switch file) as full stops. Verify the
  behaviour from the next cycle's own phase/reason line, not from the state file — an auto-resume that never fires
  looks identical to a cleared halt until you watch one cycle run.
  **An auto-resume that is coded but not firing is an outage, not a state bug** — the halt flag stays set while the
  link is already healthy (health 200, `connected:true`) and every cycle logs `cycle done (halted)`. Restart the
  loop process (stop → start) rather than hand-editing the state file: the restart re-runs the checks and, if the
  link is back, the very first cycle also drains the backlog — measured, the stuck max-hold position exited inside
  the first cycle after restart (fill +0.6 %), which is faster and safer than waiting for the watchdog window.
- **An order-pricing guard must be asymmetric by side: refusing a BUY on a stale quote is cheap, refusing a SELL is a
  stuck position.** A "recent reference quote required" guard re-fetched its own quote, timed out on that second read
  while the cycle's quote was healthy, and refused the same market exit on every cycle for hours. For sells only, fall
  back to the quote the plan already carries from this cycle and journal which source produced the reference
  (`live_quote` | `cycle_quote`); keep buys on the strict path, because an entry priced off a stale reference is the
  defect the guard exists for while a delayed exit is the defect it creates.
- **Exit orders are usually market orders, so the trigger price is not the fill — measure the book before changing the order type.**
  Measured on one book: trailing/stop exits filled 0.35–0.82 % worse than the trigger the journal recorded, and the
  trigger was then written into the journal as if it were the fill. Swapping market exits for limit exits to "fix"
  this is a trade you cannot evaluate yet and a stuck limit sell blocks the exit (sellable quantity 0, no retry).
  Two steps in this order: (1) record the book at trigger time (`current`, `bid1`, `offer1`, spread) inside the
  trade's own record so the counterfactual is measurable from real quotes, then (2) only if the numbers justify it,
  move to a marketable limit at the best bid **with** a watchdog that cancels and re-sends market if it does not
  fill within a bounded time. Never leave a limit sell working with no fallback, and never report the trigger price
  as the exit price. **Aggregate it before choosing:** quote count / mean / median / worst / share beyond 0.3%
  over all closed rows (measured on one book: 28 exits, mean **−0.245%**, worst −1.0%). Add the statutory fee/tax
  rate (~0.18% round trip) and that sum — not the assumed cost — is what the barrier grid must be re-run with;
  a +0.16%/건 cell assumed at 0.21% is underwater at a measured 0.42%. When the largest term is exit slippage,
  the next lever is execution, not the model. Recipe: `references/cost-audit.md`.
- **A limit exit ships as place → confirm → journal, never place → journal.** The existing `execute()` journals the
  fill immediately after sending, so routing a limit through it records an **unfilled** order as a closed trade and
  then the market fallback journals a second close. Implement as its own method: (1) send the limit sell straight to
  the bridge, (2) poll the broker's position quantity (bounded, e.g. 1 s interval up to 20 s) for a decrease,
  (3) journal the close at the limit price **only** when the quantity fell, (4) otherwise `cancel(order_no, code)`
  and fall back to a market order, tagging the result (`fallback="market_after_limit"`) so the audit can count
  fallbacks. Pin it with two stub bridges (fills / does not fill) and `wait_seconds=0` so tests are instant:
  the unfilled case must show exactly **one cancel + one market**, the filled case **no market**. Treat a position
  read failure as unknown (`-1`), not as flat — reading "could not read" as "no position" skips the fallback and
  leaves the stop unexecuted, the exact failure the fallback exists to prevent.
- **A cache entry without a bid is not permission to sell at market — resolve that one symbol first.** The
exit path reads `bid1` from the cycle's quote cache, and an entry that exists but carries no bid (fill-only or
partial snapshot) silently downgrades the chosen limit exit into a market order: the journal then shows
`exit_order: market` beside `exit_quote.bid1: null` while `exit_limit_first` is still on, and nobody notices
because a market sell crosses to the same bid — until the book is thin and it does not. Resolve it before
placing: one **single-code** quote call (~0.1–0.3 s, versus the 8–15 s batch), take its `bid1` for the limit,
merge the fresh quote back into the cache so the journal records the numbers the exit was priced from, and
keep market as the fail-open path only when that call also fails (log the failure). Prove it from the next
exit row's `exit_order`/`exit_quote`, not from the branch you added.
- **Close the trigger-vs-fill gap by correcting the journal, not by explaining it in a report.** When market
  exits keep filling worse than the trigger, run a post-close tool that overwrites **today's closed rows'**
  `entry_price`/`exit_price` with the broker's per-code averages (print before→after per row), then add an audit
  check that flags any row where journal exit deviates from the broker average sell by more than ~0.3 % —
  escalate the whole class to a scheduled job (e.g. 15:45) so tomorrow's stats start clean. A journal that
  overstates P&L corrupts every expectancy/win-rate judgement made from it (measured: 4 of 5 exits off by
  0.35–3.0 %, roughly 3,000 KRW of phantom profit). The same correction applies to reconciled/adopted rows.
- **Fill the path-attribution column on adopted rows too.** Any column used for per-path slots/attribution
  (`screener`, profile name, strategy) must be explicitly set when a row is adopted from the broker; leaving it
  empty drops that row out of every per-path statistic while the total still looks right (measured: two adopted
  trades carried `""`). Set a distinct value (`"reconcile"`) and cross-check that the per-path sums equal the total.
- **A sell with no matching open buy row must be journaled closed in the same call, never left open.** When the
  exit path finds no open entry it tends to insert the sell as a fresh row, which the journal then reads as an
  **open short**: the broker is flat, the journal claims a position, and the audit raises broker↔journal mismatch
  every cycle while the row's P&L stays null (measured: one `tp` exit on a name whose entry was never journaled).
  Insert the row with `screener="reconcile"` and immediately close it (`exit_ts=ts`, reason naming the missing
  entry); treat the broker's per-code realised figure as the only P&L source for that trade and say so. Fix
  existing rows with the same one-off update before the next audit run, then confirm the audit goes green — an
  unfixed row keeps re-alerting and hides new mismatches behind it.
- **Closing a thin-book position by hand: cross the spread deliberately and say so.** On an illiquid name a
  market order can sit unfilled for minutes (no bid), and a limit placed far below the last price fills but at a
  self-inflicted loss (measured: 1,840 against a 1,853 last → 15주 ≈ 195원 of pure slippage). Place the limit at
  or just inside the best bid, watch one fill, and report the difference from the last price as the operator's
  own slippage — never as the strategy's. The cancel call also needs **both** `order_no` and `code`; an
  `order_no`-only request is refused and the still-working order keeps the sellable quantity at 0.

## Post-close: 오늘 매매를 원칙으로 채점한 일지를 자동으로 남긴다

원칙 기반 매매(손익비·주도주·거래대금·추격금지·손절준수·청산근거)를 쓰는 북에서는, 마감 후 **거래별 채점 일지**를
자동 생성하는 것이 다음 세션의 규칙 조정 근거가 된다(파일 + 평일 크론, 예: `reports/trade_journal/YYYY-MM-DD.md`).

- 채점 항목은 게이트와 **같은 이름**으로: 손익비(목표/손절) · 상대강도(종목 등락률 − 그날 전 종목 같은 시각 수익률 **중앙값**) ·
  거래대금 · 거래량 배수 · 고점 근접도 · 손절 준수(실현 손실 ≤ 손절폭+슬리피지 여유) · 청산 근거(규칙 청산 vs 사고/청산 대행).
  지수 데이터 없이도 상대강도는 **횡단면 중앙값 프록시**로 계산되므로 "지수가 없어서 못 쓴다"는 변명이 성립하지 않는다.
- 분류는 두 가지가 핵심이다: **수익인데 위반이 있으면 '운'**(반복 금지로 기록), **손실인데 전부 통과면 '원칙 준수 손실'**(방식은
  유지). 이 분류가 없으면 우연한 수익이 규칙으로 승격되고, 옳은 손실이 규칙 폐기 근거로 쓰인다.
- **거래량 배수는 분봉 `volume` 이 NULL 인 원천이 섞여 있으면 계산되지 않는다**(실측: Naver 분봉 volume 전부 NULL, KIS 만 존재).
  분봉 누적 거래량으로 진입 시점 배수를 만들려다 0/None 이 나오면 **일봉 `volume` ÷ 20거래일 평균**으로 대체하고,
  어느 쪽으로 쟀는지 일지에 적는다 — 지표 이름만 같고 기준이 다른 수치를 비교하면 게이트 근거가 흔들린다.
- 일지의 용도는 판정이 아니라 **위반의 조기 발견**이다. 위반 항목이 반복되면(같은 항목 3건 이상) 다음 세션 전에
  **게이트 하나만** 조정하고, 일지에는 조정 전후 수치를 나란히 남긴다.

## Reporting to the owner

Lead with what is running (process + health output) and what changed, then the measured numbers with
how they were obtained. **For a closed trade, the journal's exit price is what the monitor saw, not the
fill**: partial fills leave the broker's per-code average sell below (or above) the journal's `exit_price`
(measured: journal +389 KRW vs broker average +126 KRW on the same 2-share round trip). Quote the broker's
average for money and say the journal figure is the trigger price, and report the day's realised total from
the broker's own daily-PnL payload; a journal whose `fees` column is 0 makes journal PnL gross, which is
another reason the two disagree.

**Verify a post-hoc "you sold too early" claim against post-exit prices before conceding anything.**
The owner reacts to the index, not to each name: on a day the index rallied from -5.5% to -2.4%, two of the
three names already exited were *below* their exit price (further falls avoided) and only one had run on.
Read the current and the day's high for each exited code, compute the missed/avoided amount per name, and
report it per name with the exit rule that fired — then fix only the rule that actually cost money (a
90-minute time exit cutting a winner, not the stop). Conceding a whole day of exits because the index
recovered is how the wrong rule gets loosened.

**When the fill was *better* than its trigger, the complaint is about stop width, not execution.** A tick
stop triggered at −0.75 % filled 0.41 % **above** its trigger while the owner still asked "why did you sell
so cheap" — because the name closed 2.5 % above the exit. Do three arithmetic steps before answering:
trigger vs fill (execution), fill vs current and vs the day's high (opportunity cost), and **stop width vs
the day's high–low range** (measured: 0.75 % stop against a 5.9 % range → the stop sat at 13 % of the range,
i.e. inside the noise, and the low of the day was below it). Report the three numbers with the rule that
fired, say plainly that the exit was not cheap relative to its own trigger, and only then discuss widening —
a stop loosened on one whipsaw is not a measured improvement. Re-measure the barrier grid first and quote
the cost of each extra 0.25 %, because a wider stop converts many small losses into fewer large ones and the
mixed result is indistinguishable from noise at this sample size.

**Per-stock returns are quoted net of fees and tax, every time.** The owner's standing ask is "수수료·세금까지 합쳐서
종목별 수익률": commission on both sides plus the sell-side tax, with the components shown
(`수수료 / 세금 / 순손익 / 순수익률`) and the rates named, not a gross price change. Compute cost basis × mark in one
program read; when the journal's `fees` column is 0 every journal-derived figure is gross, so label it gross or
convert — never present gross as the net number.

**Reading the live journal from the other OS: copy first, query second.** A WAL-mode sqlite file owned by
the running Windows process answers `sqlite3.OperationalError: disk I/O error` to a WSL reader (drvfs
locking), which looks like a corrupt database. Copy the triple — `<db>`, `<db>-wal`, `<db>-shm` — into a
temp dir and query the copy; never checkpoint or open the original read-write just to look. When copying is
inconvenient and the owning interpreter is reachable, run the query through it instead
(`C:\...\python.exe -c "import sqlite3, json; ..."`) — it opens the file inside its own OS, so there is no
cross-OS lock at all, and it prints the rows straight back to the shell. **Never hand a `C:\...` path to the WSL
interpreter**: it is not a path there, so `sqlite3.connect("C:\\...\\journal.sqlite3")` silently *creates* a file
literally named `C:\...` in the current directory, which then reads as an empty database (measured: a 24 KB stray
file in the repo root and a `trade_count_today()` of 0 that looked like a data bug). Use the `/mnt/c/...` form from
WSL or the Windows interpreter, and if a count comes back suspiciously low, check for a stray file whose name
contains a drive letter before doubting the data. Label estimates as estimates. When something is blocked on a human step, say
which step — an unattended agent that reports a stale or derived number as a live result is worse than
one that reports "cannot read this right now, here is the last measurement and why".

**Never re-type a number you did not just read from the source.** Reconstructing plan prices, quotes or
returns from an earlier print or from memory is how a fabricated data error reaches the owner (measured:
two hand-copied plan prices disagreed with the published payload, and the report claimed the producer's
data was off by +340 % — the payload was correct, and the retraction costs more than the read would have).
Pull every per-item figure with a program read in the same pass that reports it. **Cumulative totals (fills ingested, rows in a table, realised P&L to date) come from the table, never from a job's log tail** — a pipeline log's last summary line belongs to the run that wrote it, so a tail read can quote an interim count while the table already holds more (measured: a tail said 17 fills / −33,652 while the table held 21 / −34,755). Count with a query, and when the two disagree say which is the table and which is the log. And before calling a
producer's data stale, read the producer's own schedule and ask what the last *completed* input was at
that moment: a daily batch that runs pre-close legitimately carries the previous session's signal the
next morning (a holiday week stretches that to several days), so "it never refreshed" is usually a
misdiagnosis of a correct producer — check the job's own log for its last run time before saying it.

When the owner asks an open "what should we do now?", answer with (1) the measured current state as
of right now, (2) the next scheduled event and who must act on it (human step vs agent), then (3)
numbered options with an explicit recommendation — a survey of possibilities is a worse answer than a
recommended next action. When the ask is a pre-event checklist ("what has to happen before the open /
before we start"), lead with the ONE step that blocks everything, how many minutes until it expires,
and what it costs to miss that deadline; then the numbered verification steps in the order they must
run, each with the observation that proves it.

**An approval that names no item is not an approval — enumerate the candidates before acting.** "승인할게"
/ "go ahead then" arriving while several things are pending resolves nothing by itself, and one of the
candidates can be an irreversible real-money action (market orders, a cap change, a promotion). Read the
pending set from where the system itself records it (the scoreboard's/roles' `needs_human` list, your own
last reported options) and ask **one** question that lists the concrete items with their consequences; put
the action the user most plausibly means first. Never fire a live order on an ambiguous approval, and do
not read a batch instruction ("keep watching X") as carrying approval of a trading action you happened to
list earlier in the same message. Once approved, state which item you are executing in the same turn you
place it, so the transcript pairs the order with its authority.

A mid-session "how is it going?" has a fixed shape too: (1) the loop and link state in one line, (2)
what it filled since the open — code, the rule that fired (stop / take-profit), entry to exit price and
P&L, with one clause on why it fired, (3) current holdings with the mark, the move against entry, and the **distance to each position's own
stop**, computed from the journal's recorded stop width and high-water mark rather than recomputed by
hand — the line is `max(entry × (1 − stop_pct), hwm × (1 − trail))`, the trail term counting only once
the row's own `hwm_price` armed it (`hwm >= entry × (1 + arm)`) — **with arm/trail resolved from the live config, never from a hardcoded copy
inside the reporting tool**, because the pair is tuned from measured exits and a stale copy states a
confident distance to the wrong line (grep the reporting tools for the previous pair whenever the knob
moves, then re-run one and confirm the printed line changed) — and `current` being the *lower* of the
live quote and the broker's own `eval_amount / qty` mark — a holding inside ~1% of its trigger is what
the *next* cycle will actually do, and it deserves
its own short paragraph (including the case where that position's stop model predates the model now in
use, so the exit about to fire is the old setting, not the current one), 
(4) the day's realised total **on its own line** — never presented as (equity now − day-start equity),
because realised P&L is measured against the entry price while the day-start snapshot carries pre-open
marks, so the two baselines differ and the gap is not an error, (5) the entry count and, when it is
zero, the *measured* reason (a recomputed filter, not "the market is quiet"), then (6) numbered options
in the owner's language.

Answer "is it running right now?" from the OS and the wire, never from the state file alone: the
process list (with the broker terminal's own process), one link-health probe, and **a second cycle
observed** (the log grew by one cycle interval) — a halted, stale or day-closed loop still leaves a
perfectly plausible state file behind. Read that process list from the side that owns the processes: a
Windows-side loop and bridge appear in the Windows task list and never in the distro's `ps`, so an empty
`ps` is not evidence of a stopped run.

**A cumulative-return ask is an equity question, not a journal sum.** Report the broker's own equity
(cash + securities evaluation) against the account's starting capital and break it down — realised
(closed trades) plus unrealised (open cost basis vs current evaluation) — instead of forcing the two
to agree. The residual has known, nameable causes: commission/tax on sells is missing from a journal
whose fee column is 0 (derive it per code **only for a name bought and sold in the same session** —
§5 of `references/broker-vs-journal-reconciliation.md`; a position carried over from an earlier session has
no same-day buy, so the broker's per-code realised figure reads 0 and the subtraction returns the whole
gross as "cost". Then report the gross, say net is unresolved, and leave the column alone rather than
supplying a rate — and **verify the broker figure's unit before deriving anything from it**: a per-code realised P&L that arrives truncated to thousands (2,233 KRW reported as `2`) makes every derived cost noise, so a fee backfill whose dry run flags *every* row as negative or oversized cost is a **unit mismatch, not bad data** — do not apply it (a wrong cost column is worse than a zero one); get an exact-unit source (a fills/체결내역 export, or one large trade) first), a broker `cash` field that means *orderable* cash rather than settled deposit
does not close a cash identity, and the broker's evaluation price basis differs from your last quote
snapshot. Headline the broker number, label the components, and name the gap as an open item (a
reconciliation pass, not a mystery) — but compute every term of the identity from **one** source
first: a journal plan-price cost basis stirred into the broker's cash figure manufactures a gap that
is your arithmetic, not the account's, and publishing it costs a retraction. Recipe:
`references/live-status-and-pnl-reporting.md`.

