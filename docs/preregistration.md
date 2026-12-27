# Pre-registration

Status: draft, not frozen.
This document is frozen by a commit tagged `preregistration` before any outcome data is joined to Events (see [ADR-0015](adr/0015-preregistration.md)); the pipeline's `outcomes` step refuses to run until that tag exists.
The analysis code named below is part of what the tag freezes: it was written and tested on synthetic data before any outcome was joined to an Event.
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
| H4a | RQ4 | Impact ranges reach nominal coverage in every Calibration group, including 2020, 2022 and the Final holdout | Coverage and independence tests by session, after Kupiec and Christoffersen |
| H4b | RQ4 | The extracted network and the taxonomy beat the baselines on interval score and pinball loss | Diebold-Mariano tests and the Model Confidence Set |
| H4c | RQ4 | Portfolio Impact ranges reach coverage on synthetic portfolio families | Coverage tests per family |
| H4d | RQ4 | LightGBM forecasts Transfer at the Release moment differently well from an autoencoder's Latent values than from the features themselves; no direction is predicted ([ADR-0027](adr/0027-autoencoder-comparison.md)) | Two-sided Diebold-Mariano test on the pinball loss |
| HL | Lookahead | Effects in the Final holdout are not significantly smaller than before the Training cutoff | Equality tests |

## Sample

- Events are the Universe's Earnings Events and Material Events with Day 0 from 2017-01-01 (spec 4.1, 4.2), as the `events` table builds them; the Final holdout holds those with Day 0 from 2024-11-01 and is opened exactly once, with frozen models, by the tag `final-holdout`, without which the Predictive track's steps leave its Events out.
- A filing several registrants file together counts once, for the one in the Universe when it was accepted, the largest by market capitalization if several were.
- An Event's Targets are the Listed firms linked to its Source by a Link open at its first acceptance as known then: renewal periods from the evidence and reports filed by then, and a firm's delisting ending its Links only once its deregistration was filed by then (`disprop.pairs`).
- A Target's role is its relation to the Source: Supplier, Customer or Competitor; its Link attributes are the strongest of the two sides' latest evidence filed by then.
- A Target qualifies if its price was at least $5 at the close before Day 0 and it traded on Day 0; one with its own Event overlapping the Source's Announcement window is kept with a flag and left out of Transfer estimation.
- Each linked pair gets up to three Control pairs: Universe firms of the Target's SIC three-digit industry on Day 0, unlinked to the Source, qualifying as Targets do, without an Event of their own overlapping the window, nearest in log market capitalization before Day 0 within 0.5, ties to the lower CIK.

## Outcomes

Computed by `disprop.outcomes` on each firm's primary security of Day 0, with Day 0's estimates for every session of the windows:

| Outcome | Definition |
|---|---|
| Source reaction | The Source's cumulative market-model abnormal return over the Announcement window |
| Transfer | The Target's cumulative market-model abnormal return over the Source's Announcement window; over Day 0 and +1 as robustness |
| Drift | The Target's cumulative Fama-French five-factor and momentum abnormal return over the 5 and the 20 sessions after the Announcement window closes |

- The market model regresses daily returns on SPY's with Dimson betas (one lead, one lag) over sessions -250 to -21 relative to Day 0, with at least 120 one-session returns; the factor model regresses excess returns on the daily factors over the same sessions.
- Drift starts after the Announcement window, so it never overlaps Transfer; for an Event whose window is Day 0 alone, it covers Days +1 to +5 and +1 to +20.
- A window without any abnormal return has no outcome; sessions without a trade enter through the next trade's return, compared with the benchmark over the same span.
- A firm whose trading ends inside a Drift horizon keeps its abnormal returns through its last session: an acquired firm's last close already sits at the deal's terms, and a firm delisted for its performance takes a replacement return on the session after, -30% on NYSE and NYSE American (Shumway 1997) and -55% on Nasdaq (Shumway and Warther 1999).
  A delisting is one for performance when a Form 25 notice came with the last session, no record says the stock was merged or redeemed, and the company reported a bankruptcy (Item 1.03) in the year before or the median of its last 20 closes was below $1 (`disprop.delistings`).

## Fundamental co-movement (H1)

Computed by `disprop.fundamentals`: the `revenue_growth` and `h1_pairs` steps read no hypothesis' data, and `h1_panel`, which joins growth to the pairs, refuses to run before the tag.

- Unit: a calendar quarter and a Supply link open at its end as known then, the Supplier against its Customer, and up to three Control pairs: Universe firms of the Supplier's SIC three-digit industry on the quarter's last session, with no Link to the Customer open then, nearest in log market capitalization within 0.5, against the same Customer; five are ranked, ties to the lower CIK, and the first three with growth in the quarter serve.
- Outcome: the supplier-side firm's year-over-year log growth in quarterly revenue; regressor: the Customer's growth in the same calendar quarter, alone and interacted with the linked indicator and with the Supplier's Dependency on the Customer.
- Terms: Customer growth, the linked indicator, their product, the Dependency, and its product with Customer growth; control firms' Dependency is zero.
- Dependency: the revenue share in percent where the evidence states one, else its level's median share in XBRL concentration facts: 23 for the largest customer, 13 for a significant one, 6 for one mentioned (`disprop.dependency`); linked pairs without a stated Dependency are left out.
- Revenue: XBRL quarterly facts, a fourth quarter derived from its year less the first nine months where untagged, the concept chosen as for the surprise measures over the twelve quarters through the quarter, in the currency of most of the company's revenue facts, each fiscal quarter assigned to the calendar quarter its period ends in.
- Both growth variables are winsorized at their 1st and 99th percentiles in the panel, since revenue growth has long tails (the 1st and 99th percentiles of all company-quarters are -2.47 and +3.04).
- Fixed effects: the supplier-side firm's industry by calendar quarter; standard errors clustered by quarter and by supplier-side firm, as in the Explanatory track; one-sided tests of a positive linked and Dependency interaction.

## Explanatory track

- Unit: an Event and a qualifying Target or control firm (Control pairs carry the role `control`).
- Regressors: the signed intensity of each Channel, Scope and timing combination (spec 6.5), with magnitude weights 1, 2 and 3 for minor, moderate and major and Novelty weights 1 for new or changed and 0.25 for reiterated statements, interacted with the Target's role, Dependency and, for Supply shocks reaching Customers, Input specificity.
- Controls: the Source reaction interacted with role, baseline-connection indicators (same SIC three-digit code, return-correlation partner, product-similarity peer), and the Target's log market capitalization, Dimson beta and Amihud illiquidity before Day 0.
- Fixed effects: the Target's SIC three-digit industry by Day 0, absorbed; groups with a single row are dropped.
- Standard errors: clustered by Day 0 and by Target (Cameron, Gelbach and Miller 2011), with R fixest's adjustments: no parameters for the nested fixed effect, every term scaled by G/(G-1) of the dimension with fewer clusters, whose count less one gives the degrees of freedom (`disprop.explanatory.fe_ols`).
- Sign matrix cells with a predicted sign: one-sided t tests, with the Benjamini-Hochberg procedure across all such cells at a false-discovery rate of 5%.
- Cells predicting no effect: two one-sided tests with a margin of one tenth of the mean absolute estimate of the same role's predicted-nonzero cells.
- Cells without a prediction: two-sided tests, reported as exploratory.
- Headline claims: t above 3 (Harvey, Liu and Zhu 2016).
- Nested content test (H3c): the joint Wald F test of all content terms, against the model with the Source reaction alone; for Drift at Post-reaction also the walk-forward gain in pinball loss.
- Placebos: 100 Rewired placebos (each Link's `b` end exchanged with another of its type, every firm keeping its number of Links of each type and side, ten swaps a Link, seeds 1 to 100), the Control pairs themselves, and one Pseudo-Event per Event (a random session of its year at least 10 sessions from any of its Source's Events, the window's length kept, seed 20261220); the content effects must vanish on each.
- Robustness: Transfer over Day 0 and +1; size terciles; stocks below $5 included; Targets and control firms with news of their own in the Announcement window removed, an 8-K or 6-K of any item the market could first react to inside it (`own_filing`), and, for windows from 29 April 2026, a headline about them (`own_headline`, ADR-0026); four-digit SIC industries.

## Predictive track

### Forecasts

- Targets: the 5, 10, 25, 50, 75, 90 and 95% quantiles of each outcome at each Prediction moment (spec 4.4): the Source reaction and Transfer before the Event and at the Release moment, and Drift over 5 and 20 sessions at Post-reaction.
- Rows (`disprop.forecast.rows`): one per Event for the Source reaction and one per Event, Target and role for Transfer and Drift, each with its outcome and a qualified firm; Targets with an Event of their own in the window are left out of Transfer and flagged for Drift; Pre-event forecasts exist for scheduled releases, and only for Links evidenced before the cutoff, and Release forecasts for Events with Filing lag zero.
- A forecast is dated by the session it is made for: Day 0, or at Post-reaction the last session of the Announcement window.
- Features: the groups of spec 11.2 that the Prediction moment knows, numbers as they are, categories as one indicator per value, ordered Link attributes as ranks, missing values as missing; content as the components of the signed intensities, net statements per Channel, Scope and timing by magnitude and by novel or reiterated, with counts, Tone per Channel, SUE, revenue surprise and guidance changes (`disprop.forecast.content`).
- Past reactions and past Transfer are means over the last eight earlier Events whose Announcement window closed before the cutoff (`disprop.forecast.past_outcomes`).

### Models

- Every model forecasts its outcome in units of the forecast firm's 60-session idiosyncratic volatility before the Event, or the fitting rows' median where it is unknown, and is scored in returns.
- LightGBM quantile regression, one booster per level (main); linear quantile regression on the theory's interactions (twin); baselines: a volatility-scaled zero-mean distribution, the Source reaction times return correlation, and the average Transfer to industry peers, each with its training residuals' quantiles (`disprop.forecast.models`).
- Content representations swapped into the main model: none, FinBERT sentiment, the taxonomy; baseline networks swapped likewise.
- Feature representations swapped into the main model (H4d, `disprop.forecast.representations`): the features themselves; the Latent values of an autoencoder; as many principal components.
  Both compressions read every feature column scaled alike: the normal scores of its ranks among the fitting rows, to unit variance, held within five standard deviations, a missing value at the mean with an indicator column.
  They are fitted on the rows their LightGBM is fitted on, at most 300,000 drawn at random, and never on an outcome.
- The autoencoder (`disprop.forecast.autoencoder`): fully connected layers of 512 and 256 units to the Latent values and mirrored back, GELU and a dropout of a tenth of the units between them, least squared error, 6,000 updates of 1,024 rows by AdamW under a one-cycle schedule peaking at 0.008, seed 0; only its encoder is used afterwards, with its weights fixed.
- Crossing quantiles are rearranged by sorting.

### Walk-forward evaluation

- Each year from 2020, 2024 through October, is forecast by models trained on earlier Events in expanding windows of at least three years (`disprop.forecast.walkforward`); the Final holdout is forecast the same way, by models trained before November 2024.
- Within a fold the training period's last 12 months calibrate the ranges, the model is fitted on everything before them, and its settings are chosen by the pinball loss of the returns, averaged over the seven levels and within each session first, on the last year fitted, after fitting on the years before that; 20 sessions separate fitting, tuning, calibration and test.
- Tuning budget: twelve trials for every LightGBM forecaster, the same twelve settings; a compressed one's trials also draw the number of Latent values or components, three trials each of 8, 16, 32 and 64, but at most half the scaled columns.
  In each trial every level's boosting stops after 50 rounds without a lower loss, in units of volatility, on the tuning year, at most 1,000, and the final fit keeps the numbers of rounds found.

### Calibration

- Conformalized quantile regression of the 50, 80, 90 and 95% ranges (from the 25-75, 10-90 and 5-95% quantile ranges), in the model's units of volatility, separately per Calibration group, the cross of VIX tercile, Event class, size tercile and role; VIX terciles are those of the sessions the fold's model was fitted on; a group with fewer than 50 calibration scores takes the pooled correction.
- Online adaptation: dynamically tuned adaptive conformal inference per group (Gibbs and Candès 2024, Algorithm 2), step sizes 0.001 to 0.128 doubling, mixing 1/1000 and learning rate set for intervals of 500 forecasts, each forecast learnt from only once its outcome has resolved in an earlier session; a level that would widen a range without bound takes the largest calibration score.

### Scores and tests

- Scores: pinball loss, interval width, interval score (Gneiting and Raftery 2007) and coverage at 50, 80, 90 and 95% per Calibration group and year.
- The unit of every test is a session, not a forecast, since forecasts made for one session share its news: a loss is averaged within each session first, as Gu, Kelly and Xiu (2020) average stocks' errors, and a mean loss is the mean over sessions (`disprop.forecast.comparison`).
- Forecast comparisons (H4b, H4d): Diebold-Mariano with the Harvey-Leybourne-Newbold correction, two-sided, the variance counting the autocovariances of outcomes that overlap (1 session for the Source reaction and Transfer, 5 and 20 for Drift), and the Model Confidence Set at 90% with a stationary bootstrap of 1,000 draws whose mean block is the square root of the number of sessions.
- H4d is decided on the pinball loss of Transfer at the Release moment over the walk-forward years, the autoencoder's forecaster against the one on the features, at the 5% level; the other outcomes and moments, the interval scores of the 80% and 95% ranges, principal components, the volatility baseline and four other seeds of the autoencoder (1 to 4, the primary task only, with the settings already chosen) are reported beside it and decide nothing.
- Coverage (H4a): the misses beyond the nominal share, summed by session, against their long-run standard error, never below that of independent forecasts; independence as whether a session's share of misses follows that of the latest session whose outcomes were known by then; and both together (`disprop.forecast.evaluation.session_coverage_test`), per Calibration group.
  Kupiec's and Christoffersen's own tests, for series of single forecasts, serve the portfolio coverage per synthetic family (H4c), one range a day.
- The product uses the model with the lowest walk-forward pinball loss among those that read the features themselves, whose attributions name them, confirmed once on the Final holdout.

## Sign matrix

The predicted sign of Transfer for a Source shock in the stated direction; the opposite direction flips every sign.
"0" predicts no effect and is tested for equivalence; "?" makes no prediction and is tested two-sided as exploratory.

| Channel and Quantity direction | Scope | Supplier | Customer | Competitor |
|---|---|---|---|---|
| Demand down | Firm-specific | − | 0 | + |
| Demand down | Market-wide | − | − | − |
| Supply down | Firm-specific | − | −, stronger with Input specificity | + |
| Supply down | Market-wide | ? | − | + |
| Input cost up | Firm-specific | ? | ? | + |
| Input cost up | Market-wide | ? | ? | − |
| Pricing down | Firm-specific | ? | + | − |
| Pricing down | Market-wide | ? | + | − |
| Inventory down | Firm-specific | − | 0 | ? |
| Inventory down | Market-wide | − | ? | − |
| Investment down | Any | − | 0 | ? |
| Financial condition down | Firm-specific | − | − | ? |
| Financial condition down | Market-wide | − | − | − |
| Corporate control: Source acquired | n/a | − | 0 | + |
| Corporate control: Source acquires a Competitor | n/a | − | ? | + |
| Reporting integrity | n/a | ? | ? | − |
| Regulation up | Firm-specific | 0 | ? | + |
| Regulation up | Market-wide | ? | ? | − |
| Idiosyncratic | Any | 0 | 0 | 0 |

Economy-wide statements carry no Link-specific prediction, because the market model removes market-wide movement.

## Parameters

Spec section 21 holds every parameter fixed before the freeze; these are the ones the analysis code adds.

| Parameter | Value |
|---|---|
| Quantile levels | 5, 10, 25, 50, 75, 90, 95% |
| Walk-forward | First test year 2020; at least three training years; 20-session embargo; 12 calibration months |
| LightGBM's twelve settings | Learning rate 0.05; 7 or 31 leaves; at least 200, 1,000 or 5,000 rows a leaf; half or all of the columns a tree |
| Boosting rounds | Per level by early stopping on the tuning year, at most 1,000, patience 50 |
| Latent values and principal components | 8, 16, 32 or 64, three trials each, every number with every leaf size once |
| Past reactions and Transfer | The last eight Events |
| Minimum calibration scores per group | 50, else the pooled scores |
| Control pair candidates | Five ranked, the first three that qualify used |
| False-discovery rate | 5% (Benjamini-Hochberg) |
| Rewired placebos | 100, ten swaps a Link |
| Pseudo-Events | One per Event, at least 10 sessions from its Source's Events |
| Model Confidence Set | 90%, stationary bootstrap, 1,000 draws |

## To settle before the freeze

- The tuning of the linear twin; LightGBM's settings above are proposed with ADR-0027 and stand unless changed before the tag.
- The full corpus's scope (every Event, or Events of linked Sources with a random sample of the rest) and the main Research model, which the Gold set's development split decides (spec 21).
- Any field coarsened after the ambiguity checks of the Gold set (spec 9.1).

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
