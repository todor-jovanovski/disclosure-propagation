# Feasibility and scope review

Scope is decided without weighing data costs.
This document collects every cost-dependent choice and every scope addition that could be trimmed, so both can be reviewed once the spec is complete.

## Cost-dependent choices

Prices are list prices for individual use as of November 2026 and must be rechecked before buying.

| Item | Scope assumption | Cost | Fallback | What the fallback costs the research |
|---|---|---|---|---|
| Daily prices and reference data | Sharadar Bundle, full history | $69/month or $499/year | Sharadar Prices, full history ($299/year), with fundamentals, market capitalization and 13F rebuilt from SEC XBRL, cover pages and Form 13F data sets | More data engineering; no loss of coverage |
| Daily prices and reference data | Sharadar Bundle, full history | as above | Sharadar Bundle, 5 years ($29/month) | Sample shrinks to about 2021-2026: no 2008 or 2020 regimes, little room for a post-LLM-cutoff holdout, no subperiod analysis |
| Intraday prices | Massive Advanced: trades and quotes from September 2003, extended hours, delisted stocks | $199/month | FirstRate Data ($499.95 once) or MarketParquet ($79 once): trade bars only, no quotes | Thin after-hours windows are priced from trades instead of quote midpoints, so narrow-window coverage of mid and small caps shrinks |
| Intraday prices | as above | as above | No intraday data | Daily windows only: weaker separation from same-day news, no Early reaction moment, no Propagation speed results |
| Research model inference for full-corpus runs | Self-hosted or provider-hosted open-weights models (gpt-oss-120b expected, plus a verifier) on 80 GB GPUs, see [ADR-0011](../adr/0011-research-models.md) | To be estimated from corpus token counts | Smaller open models (e.g. gpt-oss-20b) | Lower extraction quality, measured on the gold set |
| Quality reference in the model comparison | Claude Opus 5.5 on the gold set only | Small, gold set only | Claude Sonnet 5.5 | Weaker reference for the decision rule |

## Scope trim candidates

Additions beyond the minimal core, with what trimming each would cost.

| Addition | Decided in | What trimming it costs |
|---|---|---|
| Material Events | [ADR-0002](../adr/0002-event-scope.md) | Loses bankruptcies and restatements, the negative-control event classes and the cross-class generalization test |
| Foreign private issuers (Form 6-K) | [ADR-0002](../adr/0002-event-scope.md) | Foreign supply-chain hubs never act as Sources |
| Narrow windows and the Early reaction moment | [ADR-0002](../adr/0002-event-scope.md), [ADR-0004](../adr/0004-nested-prediction-moments.md) | See intraday prices above |
| Exposure links and Market nodes | [ADR-0005](../adr/0005-link-types.md) | Shocks about shared inputs and end markets cannot propagate beyond firm-to-firm links |
| Ownership links | [ADR-0005](../adr/0005-link-types.md) | No control for mechanical pass-through; product loses stake-based exposure |
| Live side-by-side frontier comparison | [ADR-0011](../adr/0011-research-models.md) | No evidence on whether fresher model knowledge improves live predictions |
