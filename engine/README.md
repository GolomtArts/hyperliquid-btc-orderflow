# Section V paper execution

The Section V path processes one hypothetical BTC/USDC portfolio at a time. It uses the existing frozen order-flow family for signal timing. The Rust process evaluates each proposed paper fill. The portfolio, depth sweep, sizing and accounting run in Python. No private key, language model, exchange order endpoint or FPGA participates in this path. The separate signed testnet adapter has its own controls and does not inherit this engine.

## Run

From the repository root, use Python 3.11+ and Rust 1.68+ with Cargo. Public WebSocket streaming also needs Node 22.4+. The Rust crate has zero external dependencies.

~~~sh
cargo build --release --locked --manifest-path engine/Cargo.toml
cargo test --release --locked --manifest-path engine/Cargo.toml
engine/target/release/risk-bench
python3 -m btcflow.risk_paper --db data/baseline/btc.sqlite --hold 10 \
  --capital 1000 --max-order 100 --annual-excess .06 --annual-vol .24 \
  --daily-volume-btc 10000 --daily-vol .02 --events journal/risk-fills.jsonl
~~~

Use an existing output directory and a new event filename. For public-input paper operation replace `--db ...` with `--public-stream --record data/new-risk-tape.sqlite`. The recorded tape includes the observation clock used for quote age. Replay with the same risk limits, kill-switch state and sizing inputs. Existing Section IV tapes fall back to their receipt timestamps. Each paper run starts a fresh isolated account. Continuous deployment needs durable account-state recovery and a supervised persistent host.

## Decisions and units

- The loader uses Python's standard TOML parser for all six keys of the operator-owned [risk file](../risk/limits.toml). It validates values before passing exact basis points into the Rust worker. A malformed limit, a missing binary or an invalid worker response aborts processing. The worker uses integer micro-USDC and wide intermediates for comparisons.
- Equation 12 sets the allocation to the smallest of 12% divided by estimated annual volatility, one quarter of annual expected excess return divided by annual variance, and the configured 30% maximum. A nonpositive expected return produces zero allocation. At the guide's example inputs of 6% return and 24% volatility the weight is 26.0417%. The maximum per-order USDC amount can further reduce the requested trade. The EWMA helper implements Equation 9 with 0.94 decay and 365 periods per year for BTC. Supply only estimates known before the experiment.
- Gross exposure includes other strategies when using the Rust library. The paper adapter models an isolated one-strategy, BTC-only account. Orders are constrained by 100% maximum gross exposure and the strategy allocation cap. A drawdown of 15% from the high-water mark triggers an alert and a reduce-only flatten attempt. A 2% loss from UTC day-opening equity latches an entry halt until the next UTC day. Midpoint marks update the high-water mark. Closing orders cannot reverse the position. True reductions remain available during a loss halt. The order cap applies to new risk.
- This adapter interprets one data-age bar as **one second** for tick-driven BTC. Two bars are permitted. It blocks stale data and waits for fresh executable depth before reducing. The operator's KILL file cancels the pending local signal and stops when the next event arrives, including a final gate check before a fill. Paper orders have no resting orders at an exchange. A kill, data gap or unresolved funding boundary can leave an open paper position. The result reports that exposure explicitly. An end-of-file position stays marked at its last observed midpoint.
- Fills walk the available book. Each leg is charged 4.5 basis points and a separate modelled capacity cost, `notional × daily_vol × sqrt(size_btc / daily_volume_btc)` (Equation 13, coefficient one). This additional estimate can overlap displayed-depth effects. It is a stress assumption. Supplies of daily volume, volatility and expected return in the examples are illustrative. Funding-boundary censorship follows the frozen signal's within-hour design.

## Verification

The Rust tests cover exact boundaries, losses, stale quotes, reduction-only invariants, extreme integers and two million reproducibly generated order/account combinations. The Python integration tests cover order-by-order stream/replay parity, the kill file, drawdown flattening and visibility of positions after a gap.

To compare with fills recorded during the two earlier market captures, extract their SQLite tapes, summaries and paper fill journals into separate directories and run:

~~~sh
python3 -m scripts.check_risk_replay data/baseline data/section-iv-cloud
~~~

The check matched timestamps, sides, quantities and both fill prices for all 14 completed simulated round trips across the four related horizons and two captures. The captures reused common entry signals across horizons. The 300-second portfolio ended with one open position in each sample. The [replay report](../research/results/section-v-replay.json) includes each result. It supplements the frozen Section III verdicts.

The Rust benchmark reports p50 and p99 over 100,000 samples after warmup. A same-host regression check can supply the previously accepted p99 budget in nanoseconds as a positional argument. The isolated check on the development host measured p50 42 ns and p99 84 ns including timer overhead. The persistent Python-to-Rust pipe measured p50 6,666 ns and p99 13,208 ns across 10,000 round trips. These measurements exclude networking, market feeds, exchange processing and any real order.
