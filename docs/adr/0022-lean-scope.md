---
status: accepted
---

# Lean scope: completion speed, free data and one low-end GPU

On 5 December 2026 the author changed the binding constraints: the thesis is optimized for completion speed, uses only free data, and runs its language models on one low-end GPU (16-24 GB), while staying thesis-worthy and credible.
This replaces the earlier rule that only the budget or the available data could cut scope and that development effort carried no weight.
The scope keeps the one new claim, that disclosure content decides how a shock spreads along company links, and everything that makes it credible at low compute cost: point-in-time data, Verified quotes, Masking, Control pairs, Rewired placebos, the Pre-registration, walk-forward evaluation, the Final holdout and the Prospective forecast log.
It defers what is heavy in compute, in paid data, or in analysis load relative to its value, and records each deferred item with its extension point in [docs/future-work.md](../future-work.md).
Three course projects (Smart Mobile Applications, Ambient Intelligence, Applied Machine Learning) are delivered as separable parts of the thesis system, in that order.

## Considered Options

- Keeping the full design: it needs billions of tokens through 80 GB-class GPUs, a paid price feed, a paid labeling panel and the largest analysis surface.
- A smaller thesis without content typing (the network plus calibrated forecasts): faster, but it loses the new claim and lands close to existing studies.
- A new topic closer to the course subjects: discards the finished design and gains no credibility.

## Consequences

- Kept or restored because they are cheap in compute: Supply and Competition links from one extraction pass over annual reports; foreign private issuers' earnings releases, so hubs such as TSMC act as Sources; Material Events of item-defined kinds; the Pre-event moment; Baseline ranges and portfolio aggregation; the FinBERT and product-similarity baselines; Context feeds in the app.
- Deferred: intraday Narrow windows and the Early reaction moment; Exposure links, Market nodes and Ownership links; Path patterns and the depth ablation; identification of unnamed counterparties and Inferred links; the ChronoBERT replication; the verifier model, the Labeling panel and the frontier quality reference; materiality classification of frequent filing items; Link updates between annual reports; three of the six baseline networks; the web app and Scenario explorer; Dagster, DuckLake, PostgreSQL and MLflow.
- Hypotheses cover direct Links only, superseding the two-hop hypotheses and the depth ablation of [ADR-0008](0008-propagation-depth.md).
- Every deferred item stays addable without restructuring, through the extension points in [spec section 14.1](../spec.md#141-extension-points).
- Free data leaves survivorship gaps before cover-page ticker tagging became mandatory (2019-2021) and delays live prices by 15 minutes; Sharadar remains the upgrade path ([ADR-0003](0003-data-sources.md)).
