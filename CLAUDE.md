# BTC/USDC perpetual research mandate

Trade research is scoped to the native BTC perpetual on Hyperliquid, with accounting in USDC. The six-page guide supplied by the operator specifies the research process. The order-flow rule in btcflow/engine.py is one candidate. Its constants and holding periods originated in this repository.

Use the six roles in .claude/agents. Handoffs are individual JSON records in journal/ with a UTC timestamp, author, hypothesis ID, input paths and hashes, strategy revision, trial count, and decision. Write a new record for each handoff. Treat old records as immutable. Cite the source of each number. Preserve unsuccessful trials and register variants before viewing the holdout. Keep raw data in data/ with its as-of timestamp, hash and venue. Keep operator data, secrets and logs outside public commits.

Only the independent validator can propose an approved entry, after every gate in .claude/skills/backtest-gates/SKILL.md passes on the same frozen revision. Approval grants access to paper testing only. The registry starts empty. This first section defines roles and evidence requirements. Until the protected registry writer and permission controls are implemented and verified, leave it empty. Effective model, tools and separation of roles must be checked in the running environment.

Keep signing credentials out of research sessions. The operator controls risk limits, account access, and promotion. Follow the paper's ladder: research, at least 60 days on the paper plan, operator-authorized 1–2% pilot, then scale under the guide's live metrics and drawdown rules. A code test, a simulated fill, a testnet fill, a venue rejection, and a real-money fill are distinct journal events. A successful order verifies execution only.

At each implementation milestone, present the changed files and evidence for operator review. Stop before proceeding to the following section. Run the Section III evaluator with python -m research.backtest. Section VI cloud schedules remain a later milestone.
