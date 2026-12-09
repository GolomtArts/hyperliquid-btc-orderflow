# Research handoff

The Section III evaluator implements the validation rules defined by the Section II roles. Model names and effort match Table III. The table names six seats using four distinct model IDs. Review the effective model once an authorized Claude runtime is available. The schedules in the role files describe intended jobs. Installing these files alone does not schedule any cloud runs.

Use strategies/ for frozen candidate definitions, data/ for local immutable data, journal/ for local handoffs, registry/approved.json for independently admitted paper candidates, risk/ for operator-owned limits, and btcflow/ for the existing BTC adapter. Section V introduces the independent execution and sizing work. Section VI introduces the operating schedule after prior gates pass.

Create machine-local working directories with `mkdir -p data journal engine`. Listing 8 values are specified in risk/limits.toml for the later engine. Existing STOP and USDC daily-loss controls continue to describe the separate testnet adapter.

## Baseline evidence

The verified mainnet-data paper run produced two entry events. The 10, 30 and 60 second variants completed two round trips apiece. The 300 second variant completed one. Every reported realized net result was negative under the baseline one-way 4.5 bp fee. All four candidates are unapproved. The sample-size gate fails for every variant. No independent Claude validation or statistical verdict is claimed for this baseline. The source run and immutable capture revision are recorded in strategies/orderflow-candidates.json.

## Section III

Run the same offline evaluator for every candidate. Its BTC adapter replays the frozen order-flow engine in arrival order; its daily-bar adapter implements Listing 5 for SPY. Tests cover signal shifts, both sides of a reversal, duplicate and future prints, and cost stress. These four BTC variants share entry timestamps and are counted as four related trials.

| BTC hold | Completed | Realized net USDC | Realized net at 2× costs | Decision |
|---|---:|---:|---:|---|
| 10 s | 2 | -0.17179 | -0.35565 | Reject |
| 30 s | 2 | -0.22609 | -0.40996 | Reject |
| 60 s | 2 | -0.35863 | -0.55444 | Reject |
| 300 s | 1 | -0.09395 | -0.18590 | Reject; one open leg at cutoff |

[BTC seven-gate reports](results/btc-capture-48313319983.json) · [SPY seven-gate report](results/spy-reference.json)

### Reproduce

Use Python 3.11+ from the repository root. The workflow artifact has a seven-day retention period. Keep the verified archive locally for later replay. Extract the closed database only after confirming the included WAL is empty.

~~~sh
gh api repos/GolomtArts/hyperliquid-btc-orderflow/actions/artifacts/16291518863/zip > /tmp/btc-section-iii.zip
shasum -a 256 /tmp/btc-section-iii.zip
# Expected 75243a895d3ccfec7a612f2bf3cff9ea10b17549e9d941b263450266cd7195a7
unzip -l /tmp/btc-section-iii.zip
unzip /tmp/btc-section-iii.zip btc.sqlite -d data/baseline
python3 -m research.backtest --btc-tape data/baseline/btc.sqlite --output journal/btc-review.json
curl -fLo data/spy.csv https://raw.githubusercontent.com/quantstart/qstrader/e6d86a3ac3dc507b26e27b1f20c2949a69438ef7/data/SPY.csv
python3 -m research.backtest --spy-csv data/spy.csv --output journal/spy-review.json
python3 -m unittest discover -s tests -v
~~~

Reports record hashes of inputs and evaluator. Existing journal output paths are protected against overwrite. Each BTC record identifies its candidate by its engine, evaluator, settings and holding period. The evaluator has no broker connection and does not write registry approvals.

### Validation conventions

- Event replay audits the first executable book after the decision and 250 ms latency. Actual recorded entries must use a later exchange book timestamp. At the fixed 100 USDC target, fills walk displayed depth. A stressed fill charges an additional copy of entry and exit fees plus the full realized execution shortfall versus contemporaneous book midpoints on both legs. Latency remains at its baseline. The entry rule avoids funding settlements. Censored or unclosed trades prevent a passing BTC cost gate.
- For daily BTC statistics, start each complete evaluation span with 100 USDC equity per variant. Divide each UTC day's realized net by prior equity. The funding-boundary rule keeps completed positions inside a single UTC hour. Use consecutive UTC days with books within 3 seconds of their boundaries. Gaps or stale data inside the span and censored or open inventory invalidate statistics. No zero-return padding of outages. Use 365 annual periods for BTC and 252 for SPY. Short captures produce no daily observations.
- Test the final 30% separately. Six nonoverlapping evaluation blocks follow an initial warmup block. The rule is frozen with no parameters fit on test blocks. The significance test uses daily mean divided by sample standard error, matching the guide's unadjusted t-statistic. DSR uses daily Sharpes, their cross-trial sample variance, skewness and non-excess kurtosis. Dependence among overlapping candidates or autocorrelated daily returns can affect the interpretation.
- A validator must independently archive the holdout reservation before the cutoff and verify its provenance. Supply it with `--plan`. It records `family_sha256`, offset-aware `frozen_at`, `first_evaluation_date`, `last_evaluation_date`, `first_holdout_date`, `holdout_unseen` and `complete_trial_ids` (all candidate hash strings, including failures). IDs can be obtained from a development tape under the same evaluator. Pass other archived trial returns via `--prior-ledger` using `{"trials":{"<id>":{"dates":[...],"daily_returns":[...]}}}`. Every prior trial must align to the exact evaluation calendar. An omitted/inconsistent ledger leaves DSR incomplete. A supplied reservation is an operator attestation; the program cannot authenticate when a document was created or detect unreported trials.
- SPY is the guide's historical control. The fixture uses the pinned QSTrader dataset, 4,026 adjusted opens from 2000-01-03 to 2016-01-04. Buy-and-hold enters at the next open and ends marked with one open position. It completes zero round trips, so it fails the 100-trade gate even though its marked return is positive. Its public final 30% is retrospective. No admission or real-money executions follow from either report.

## Section IV

Market data uses the native Hyperliquid BTC perpetual. Historical hourly candles and hourly funding are public read-only requests. Live market subscriptions provide BTC depth and trade prints. The research process needs no Claude API key, trading API wallet, account address or signed exchange requests to collect these datasets. A funded testnet account and an authorized testnet signer would be separate requirements for an exchange-acknowledged test order.

### Hourly history and validation

~~~sh
python3 -m research.market_data download --start 2026-11-09 --end 2026-12-09
# Use the valid directory printed by the previous command.
python3 -m research.market_data verify data/hyperliquid/valid/<capture-id>
~~~

Dates are UTC, with the end exclusive. The 30-day development sample has 720 completed hours for each stream. Download saves original page bytes, request bodies, collection times and SHA-256 hashes. It checks every expected hour in order, BTC identity, OHLC bounds, nonnegative size and count, finite signed funding rates, and close-to-close jumps beyond ten trailing standard deviations (up to 168 prior returns, beginning after 24). Invalid or incomplete downloads land in quarantine with a reason. Split, dividend and stock-delist adjustments do not apply to this BTC perpetual. Funding remains a signed cashflow input for positions spanning a settlement.

The readback function `research.market_data.load_hourly(directory)` verifies checksums and continuity before returning observations. It exposes the funding event timestamp separately from the earliest completed-bar availability. Exchange event time is a lower bound on information availability. The public REST history does not establish historical client receipt times or old revisions. The acquisition manifest is available in [the repository](results/btc-hourly-20261109-20261209.json).

The candle API retains the most recent 5,000 observations per interval. The reader requests at most 480 hours per page. Additional pages do not restore expired history. Hourly candles and funding can support price and carry research. They cannot reconstruct seconds-scale order flow, feed latency, consumed depth, or the number of taker trades at each side. For this strategy use arrival-ordered depth and prints. Historical exchange archives may have gaps and requester-paid transfer charges. This implementation uses the public endpoints only.

### Frozen BTC order-flow window

The [reservation](plans/btc-orderflow-30d.json) fixes the four existing trials, evaluator family and dates before the first full day. The 21 development days are December 12, 2026 through January 1, 2027 UTC. The final nine days are January 2–10, 2027 UTC. Thirty days is the chosen evaluation span, not a sufficient observation count or a guarantee of significant results. Development downloads enforce the holdout cutoff.

For an operator-managed persistent capture host:

~~~sh
python3 -m btcflow record --db data/reserved-btc.sqlite --plan research/plans/btc-orderflow-30d.json
~~~

This recorder saves public market fields inside the date window, preserves arrival order and reconnect gaps, and computes no signals or performance. Use a dedicated tape on persistent storage. After interruption, the same command appends to the same window. A collector must be running by the first boundary and remain healthy throughout. No persistent host or cloud schedule is provisioned by this change. A manual Actions paper check is a bounded development run. Keep the reserved recording inaccessible to researchers and run the independent evaluator after the end. Missing or invalid coverage leaves gates incomplete.

### Connectors and source reuse

| Component | Reuse for this market |
|---|---|
| Existing btcflow feed and depth decoder | Source of arrival-ordered public BTC L2 and trades |
| Official Hyperliquid Python SDK (MIT) | Existing optional signed testnet adapter. Keep its credentials out of research sessions |
| CCXT (MIT), Table V | Alternative exchange data client. Native public endpoints cover this single venue |
| TradingAgents (Apache-2.0), Table V | Reference for division of research roles |
| NautilusTrader (LGPL-3.0), Table V | Reference for shared execution/replay design in the later Rust stage |

The new reader uses Python's standard library. The direct-edit hook in .claude/settings.json returns exit code 2 on edits to risk limits, environment secrets, raw data, the registry and the frozen research plan. It also protects its own configuration. For agents with shell or external tools, enforce read-only filesystem permissions and provision only read-only connectors at deployment. News and event-driven hypotheses require separately timestamped sources.

[Exchange info endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint) · [Funding history](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/info-endpoint/perpetuals) · [Official historical archive](https://hyperliquid.gitbook.io/hyperliquid-docs/historical-data)

The [additional public capture](https://github.com/GolomtArts/hyperliquid-btc-orderflow/actions/runs/48411705457) observed 887 fresh books and 8,840 market trade prints over 478.993 seconds, with 477.083 seconds of continuous book coverage. The captured fills matched offline replay byte-for-byte. Two shared entries completed two round trips each at 10, 30 and 60 seconds and one at 300 seconds. The last 300-second position remained open at the cutoff. The [frozen evaluator report](results/btc-capture-48411705457.json) records all seven gates. Both December 9 captures are development data.
