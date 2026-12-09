# Hyperliquid BTC Order Flow

A BTC/USDC perpetual-futures research and execution system for Hyperliquid. It records BTC level-two books and taker trades, tests a short-horizon order-flow hypothesis and can submit signed IOC orders for a single selected holding period. The strategy is deterministic. There is no LLM in the order path and no API subscription for a language model.

**Release status:** research prototype. The included example is synthetic. The repository makes no claim of exchange acceptance, continuous uptime, trading performance or a profitable holding period. Signed execution requires separate account-level testing.

The [Section III backtester, reproduction steps and seven-gate reports](research/README.md#section-iii) cover the original BTC capture and the SPY control.

The Section II review files are in .claude/agents, .claude/skills and research/. The public order-flow capture is one candidate family under review. Its results do not grant paper admission or authorize a funded deployment.

The [Section IV market-data pipeline and frozen BTC window](research/README.md#section-iv) use public Hyperliquid endpoints without trading credentials.

The [Section V paper engine](engine/README.md) adds compiled pre-trade limits, volatility and Kelly sizing, and capacity costs. Build its Rust crate before running the full test suite.

## Run from the repository root

Use Python 3.11+ on Linux or macOS. Streaming also needs Node.js 22.4+ for its built-in WebSocket client. The offline example and replay use the Python standard library.

~~~sh
python3 -m btcflow demo
cargo build --locked --release --manifest-path engine/Cargo.toml
python3 -m unittest discover -s tests -v
python3 -m btcflow paper --db runtime/btc-mainnet.sqlite
~~~

The paper command opens a public WebSocket, subscribes to BTC incremental l2 depth and trades, records incoming messages in arrival order and updates four simulated portfolios. It prints a JSON summary every minute. Leave it running on an always-on host with synchronized time and adequate disk space. Each reconnect adds a gap marker. Ctrl-C closes the stream. Restarting appends to the same network-specific tape and starts a fresh paper session. Run replay to aggregate recorded sessions. Uninterrupted operation has not been benchmarked.

~~~sh
python3 -m btcflow replay --db runtime/btc-mainnet.sqlite --fee-bps 4.5 --latency-ms 250 --fills runtime/replay-01.jsonl
~~~

The fills path must be new. Paper trade sizes and fees are configurable examples. The fee argument is basis points per side. Look up your own taker rate and model both entry and exit. The paper tape stores normalized BTC depth snapshots and public trade messages and grows with traffic. To archive a tape, stop its writer and use SQLite's backup API or keep the SQLite WAL files together with the database.

## What the signal tests

For the last three seconds of BTC trades, compute signed taker notional divided by total taker notional. The hypothesis requires at least three unique prints, absolute imbalance of at least 0.65, and depletion of the opposite best quote over at least one second. Depletion means the quote moved away, or the size at the same best price fell by at least half. The bearish rule is symmetric. Aggregated snapshots cannot distinguish every cancellation from a fill. Deduplication uses exchange time and trade ID within this BTC-only stream.

A decision becomes eligible on a later book after the configured latency. Paper fills walk displayed depth on the correct side; missing depth skips the fill. The four paper portfolios share one entry, then exit independently after 10, 30, 60 or 300 seconds plus exit latency. A fresh cohort starts after all four legs finish. The strategy skips new cohorts during the last 310 seconds of each UTC hour to keep the comparison within one funding period. An exit that crosses that boundary is censored. Each holding period represents a separate hypothetical account.

The report gives realized net USDC, win count and realized peak-to-trough drawdown per horizon. Gaps, stale books and insufficient exit depth can censor outcomes. A gap does not imply a flat economic position. Review censored counts and pending/open horizons alongside completed trades. Large censoring can bias results. Displayed depth cannot establish passive queue position or guarantee a fill. The simulator uses taker orders; latency is an assumption. Hold out later dates before comparing horizons, and report the results again on untouched data after choosing one.

## Verify a real BTC feed

Run the read-only **BTC mainnet paper check** under GitHub Actions, or invoke it locally from the repository root. The output directory must be new.

~~~sh
python3 -m scripts.check_feed --seconds 420 --output runtime/first-capture
~~~

The check records public BTC books and trades, replays the SQLite tape, and compares the entire fills file and portfolio summary with the online paper run. It stops early if either feed never arrives during the first minute. It requires fresh book-to-book intervals of at most three seconds to cover at least 85% of the requested window and at least one BTC trade print. A capture can pass with zero signals. Check the recorded gaps, stale books, unfinished positions and trade counts before interpreting the result. The tape omits participant addresses. The manual workflow keeps the tape, fills and JSON summary as downloadable artifacts for seven days.

## Signed account execution

Use an approved API agent and a dedicated traditional perpetuals account. Set HL_ACCOUNT to the funded account's public address and HL_AGENT_KEY to its agent's signing key via your local secret manager. Use the same state file for the lifetime of that account and run one executor per account. Signed execution in this research revision targets testnet. No signing key is needed for the paper command.

~~~sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-trade.txt
python -m btcflow trade --network testnet --state runtime/testnet.sqlite --hold 30 --notional 100 --daily-loss 10
~~~

The example uses a 100 USDC target position and a 10 USDC account equity loss threshold, solely to demonstrate the arguments. The worker reads fresh account equity, positions and open orders, submits marketable limit IOC orders at prices within visible depth, records actual filled quantity, and exits using reduce-only IOC. An IOC's unfilled remainder expires. Only one BTC position is managed. The selected live horizon can start another trade after returning flat, so its entry schedule may differ from the paired research study. Account equity reflects actual fees and funding. Conservative sizing reserves the requested notional against available account equity. The account's existing exchange leverage and margin configuration applies.

Place a file named STOP in the working directory to block entries and request a reduce-only exit on fresh books. Set a custom path with --stop-file. The UTC daily loss threshold uses equity at the first reconciliation of that UTC day and latches until the next UTC day. It is checked on startup, before an entry and periodically while books are arriving. A stopped process, unavailable venue, thin book or disconnected feed can leave an open position. Ctrl-C stops the process and may leave the position open. Observe the exchange account until flat. Restarting with the original state resumes a confirmed position using its persisted exit deadline.

Every signed action records a unique client order ID before sending. On an ambiguous response the process stops. Inspect the journal, exchange orders, fills and actual position. Resume only once they reconcile. If operator intervention flattened the account after an ambiguous order, archive the old database and start a new one after verifying the order has reached terminal status and no open orders or positions remain. This resets the daily equity baseline. Unrelated trading or deposits/withdrawals affect account-level limits. Use the same attributed account for signing and reconciliation.

The research-stage CLI and SDK connection factory reject mainnet order routing. Public mainnet data remains available to the paper command. The paper and replay paths cannot place orders.

## Sources and license

- [Hyperliquid WebSocket subscriptions](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/websocket/subscriptions)
- [Exchange endpoint](https://hyperliquid.gitbook.io/hyperliquid-docs/for-developers/api/exchange-endpoint)
- [Official Python SDK](https://github.com/hyperliquid-dex/hyperliquid-python-sdk)
- [Fees](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/fees) and [funding](https://hyperliquid.gitbook.io/hyperliquid-docs/trading/funding)

MIT. See LICENSE.
