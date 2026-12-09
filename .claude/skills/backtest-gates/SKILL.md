---
name: backtest-gates
description: Independently validate a frozen BTC strategy using the seven tests from Table IV before admission to paper trading.
---
Use the shared research/backtest.py only. Record candidate hash, data hash, trial ledger revision, test cutoff, number of trials, costs and effective evaluator version. Until the runner and all required inputs exist, return INCOMPLETE and leave the registry empty. Reject a failed gate. Never substitute a passing software test for a trading statistic.

| Gate | Required evidence | Pass condition |
|---|---|---|
| Look-ahead | Signal generated at close, earliest simulated fill next bar open; timestamp and shifted-input unit tests | Shift test passes |
| Sample size | Completed round trips for this particular candidate and parameter set | At least 100 |
| Costs | Fees and slippage doubled; account separately for actual signed funding across settlement dates and capacity at the proposed size | Net result remains positive |
| Unseen data | Chronologically final 30% isolated from candidate discovery, tuning and selection | Holdout Sharpe at least 0.5 |
| Walk-forward | Six chronological rolling evaluation windows, using only preceding information in each fit | Profitable in at least five |
| Significance | Daily return series, defined annualization and observation count; retain test statistic | t strictly greater than 3 |
| Selection bias | Deflated Sharpe per Equation 4, including trial Sharpe dispersion, skew, non-excess kurtosis and all logged trials, including failures | DSR at least 0.95 |

For each gate write observed value, threshold, status and inputs to journal/<id>.json. Preserve missing inputs as unavailable. The sample gate counts a strategy's round trips once: four hypothetical exit horizons do not create four independent market events. Treat changed parameters as additional trials. Record any overlap between validation windows or strategies. The seven-minute public capture is engineering evidence, not a holdout.

Each verdict references the candidate's immutable revision. A changed candidate requires a new trial. Only when all seven pass may the validator send its paper-admission decision to the registry. Use separate records for order submission, exchange acceptance, fill, round-trip net P&L and promotion.
