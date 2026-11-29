# Pre-registration

Status: draft, not frozen.
This document is frozen by a tagged commit before any outcome data is joined to Events (see [ADR-0015](adr/0015-preregistration.md)).
The Sign matrix, metrics, filters, model sets and decision rules are in [the spec](spec.md) (sections 7 and 21) and are copied here before the freeze.

## Hypotheses

| ID | Research question | Hypothesis | Test |
|---|---|---|---|
| H1 | RQ1 | A Supplier's sales growth responds more strongly to its Customer's sales growth than for Control pairs, and more strongly with higher Dependency | Fundamentals panel regression with clustered errors |
| H2a | RQ2 | Shock content explains the Source's own reaction beyond SUE, revenue surprise and guidance change | Incremental significance and walk-forward gain |
| H2b | RQ2 | Reiterated statements accompany smaller Source reactions than new ones, and material Events larger ones than routine ones | One-sided tests, excluding Gold set development-split Events |
| H3a | RQ3 | Transfer exists along Links beyond industry-by-date movement, relative to Control pairs | Explanatory track |
| H3b | RQ3 | Each Sign matrix cell has its predicted sign | One-sided, false-discovery-rate corrected; cells predicting no effect tested for equivalence; cells without a prediction two-sided and exploratory |
| H3c | RQ3 | Content adds explanatory and predictive power beyond the Source's own reaction at Early reaction and Post-reaction | Nested models and walk-forward gain |
| H3d | RQ3 | Transfer increases with Dependency, and with Input specificity for Supply shocks reaching Customers | Interaction terms |
| H3e | RQ3 | Market-wide statements reach exposed firms through Market nodes | Exposure-link terms, at both the HS and the BEA level |
| H3f | RQ3 | Two-hop Path patterns carry their predicted signs | One-sided, false-discovery-rate corrected |
| H3g | RQ3 | Two-hop Transfer arrives later than one-hop Transfer | Intraday timing comparison |
| H3h | RQ3, secondary | Content-conditioned Drift exists | Explanatory track; calendar-time portfolios after spread-based costs as the economic-significance check |
| H4a | RQ4 | Impact ranges reach nominal coverage in every Calibration group, including 2008, 2020, 2022 and the Final holdout | Kupiec and Christoffersen tests |
| H4b | RQ4 | The network and taxonomy beat baselines on interval score and pinball loss | Diebold-Mariano tests and the Model Confidence Set |
| H4c | RQ4 | Portfolio Impact ranges reach coverage on synthetic portfolio families | Coverage tests per family |
| HL | Lookahead | Effects in the Final holdout are not significantly smaller than before the Training cutoff, and core effects replicate with ChronoBERT labels | Equality tests and replication |

## Descriptive results

- The depth at which real Links stop beating the Rewired placebo.
- Extraction, entity resolution and mapping accuracy by stratum.
- Links absent from every baseline network.
- The Research model comparison.

## Reporting rule

Every hypothesis above is reported whatever its result.
Anything added after the freeze is labeled post hoc.
Headline claims require t > 3.
