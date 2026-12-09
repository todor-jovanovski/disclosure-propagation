# Pre-registration

Status: draft, not frozen.
This document is frozen by a tagged commit before any outcome data is joined to Events (see [ADR-0015](adr/0015-preregistration.md)).
The Sign matrix, metrics, filters, model sets and decision rules are in [the spec](spec.md) (sections 7 and 21) and are copied here before the freeze.
Hypotheses that belonged to deferred parts of the design (Market nodes, two-hop Path patterns, intraday timing, ChronoBERT replication, materiality) are listed in [future-work.md](future-work.md), not here.

## Hypotheses

| ID | Research question | Hypothesis | Test |
|---|---|---|---|
| H1 | RQ1 | A Supplier's sales growth responds more strongly to its Customer's sales growth than for Control pairs, and more strongly with higher Dependency | Fundamentals panel regression with clustered errors |
| H2a | RQ2 | Shock content explains the Source's own reaction beyond SUE, revenue surprise and guidance change | Incremental significance and walk-forward gain |
| H2b | RQ2 | Reiterated statements accompany smaller Source reactions than new ones | One-sided test, excluding Gold set development-split Events |
| H3a | RQ3 | Transfer exists along Links beyond industry-by-date movement, relative to Control pairs | Explanatory track |
| H3b | RQ3 | Each Sign matrix cell has its predicted sign | One-sided, false-discovery-rate corrected; cells predicting no effect tested for equivalence; cells without a prediction two-sided and exploratory |
| H3c | RQ3 | Content explains Transfer beyond the Source's own reaction, and adds predictive power for Drift at Post-reaction | Nested models: joint Wald tests and walk-forward gain |
| H3d | RQ3 | Transfer increases with Dependency, and with Input specificity for Supply shocks reaching Customers | Interaction terms |
| H3e | RQ3, secondary | Content-conditioned Drift exists | Explanatory track; calendar-time portfolios after spread-based costs as the economic-significance check |
| H4a | RQ4 | Impact ranges reach nominal coverage in every Calibration group, including 2020, 2022 and the Final holdout | Kupiec and Christoffersen tests |
| H4b | RQ4 | The extracted network and the taxonomy beat the baselines on interval score and pinball loss | Diebold-Mariano tests and the Model Confidence Set |
| H4c | RQ4 | Portfolio Impact ranges reach coverage on synthetic portfolio families | Coverage tests per family |
| HL | Lookahead | Effects in the Final holdout are not significantly smaller than before the Training cutoff | Equality tests |

## Descriptive results

- Extraction, entity resolution and classification accuracy by stratum.
- Links absent from every baseline network.
- The Research model comparison.
- The share of delisted firms the ticker map recovers.
- Coverage of live forecasts in the Prospective forecast log.

## Reporting rule

Every hypothesis above is reported whatever its result.
Anything added after the freeze is labeled post hoc.
Headline claims require t > 3.

## Data seen before the freeze

- 9 December 2026: a coverage check of Baseline ranges printed their coverage on windows containing the company's own Events (65.8% for the 80% one-day range, 82.7% for the 95% range), an aggregate of Source reaction magnitudes without any content, Link or Target information; it informed no decision.
