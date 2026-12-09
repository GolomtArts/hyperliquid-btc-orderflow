# Research handoff

The operator reviews the Section II role definitions before the Section III common backtester is implemented. Model names and effort match Table III. The table names six seats using four distinct model IDs. Review the effective model once an authorized Claude runtime is available. The schedules in the role files describe intended jobs. Installing these files alone does not schedule any cloud runs.

Use strategies/ for frozen candidate definitions, data/ for local immutable data, journal/ for local handoffs, registry/approved.json for independently admitted paper candidates, risk/ for operator-owned limits, and btcflow/ for the existing BTC adapter. Section V introduces the independent execution and sizing work. Section VI introduces the operating schedule after prior gates pass.

Create machine-local working directories with `mkdir -p data journal engine`. Listing 8 values are specified in risk/limits.toml for the later engine. Existing STOP and USDC daily-loss controls continue to describe the separate testnet adapter.

## Baseline evidence

The verified mainnet-data paper run produced two entry events. The 10, 30 and 60 second variants completed two round trips apiece. The 300 second variant completed one. Every reported realized net result was negative under the baseline one-way 4.5 bp fee. All four candidates are unapproved. The sample-size gate fails for every variant. No independent Claude validation or statistical verdict is claimed for this baseline. The source run and immutable capture revision are recorded in strategies/orderflow-candidates.json.
