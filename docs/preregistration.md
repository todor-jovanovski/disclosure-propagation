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

- Events are the Universe's Earnings Events and Material Events with Day 0 from 2017-01-01 (spec 4.1, 4.2), as the `events` table builds them; the Final holdout holds those with Day 0 from 2024-11-01 through 2026-10-31, two full years, and is opened exactly once, with frozen models, by the tag `final-holdout`, without which the Predictive track's steps leave its Events out.
- A filing several registrants file together counts once, for the one in the Universe when it was accepted, the largest by market capitalization if several were.
- An Event's Targets are the Listed firms linked to its Source by a Link open at its first acceptance as known then: renewal periods from the evidence and reports filed by then, except while either firm was known to be delisted: no trade of its shares for five sessions with a delisting notice from thirty days before the last one on, or for sixty without a notice (`disprop.pairs`, `disprop.delistings`).
- A Target's role is its relation to the Source: Supplier, Customer or Competitor; its Link attributes are the strongest of the two sides' latest evidence filed by then within the Link's current Validity period.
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

- Unit: an Event and a qualifying Target or control firm, once each: a firm linked in two roles is one row with both, and a control firm of several Targets is one row (`disprop.hypotheses`, [ADR-0028](adr/0028-explanatory-specification-and-live-forecasts.md)).
- Events: those before the Final holdout; HL alone also reads the holdout's.
- Regressors: the signed intensity of each Sign matrix row, realized and forward-looking statements together, with magnitude weights 1, 2 and 3 for minor, moderate and major and Novelty weights 1 for new or changed and 0.25 for reiterated statements, once alone, which the control firms carry too, and once times each role; the shocks without a prediction (economy-wide statements, divestitures, spin-offs, acquisitions of others than a Competitor) enter the same way.
  An acquisition is of a Competitor if the statement names it as one or it has an open Competition link with the Source.
- A term stated by fewer than 30 Events in its role is left out and reported as not estimated.
- Controls: the Source reaction alone and by role, the roles, baseline-connection indicators (same SIC three-digit code, return-correlation partner, product-similarity peer), and the firm's log market capitalization, Dimson beta and Amihud illiquidity before Day 0; for Drift also the firm's own Transfer and whether it had an Event of its own.
- Fixed effects: the Target's SIC three-digit industry by Day 0, absorbed; groups with a single row are dropped.
- Standard errors: clustered by Day 0 and by Target (Cameron, Gelbach and Miller 2011), with R fixest's adjustments: no parameters for the nested fixed effect, every term scaled by G/(G-1) of the dimension with fewer clusters, whose count less one gives the degrees of freedom (`disprop.explanatory.fe_ols`).
- Sign matrix cells with a predicted sign: one-sided t tests, with the Benjamini-Hochberg procedure across all such cells at a false-discovery rate of 5%.
- Cells predicting no effect: two one-sided tests with a margin of one tenth of the mean absolute estimate of the same role's predicted-nonzero cells.
- Cells without a prediction: two-sided tests, reported as exploratory.
- Headline claims: t above 3 (Harvey, Liu and Zhu 2016).
- H3a: the joint Wald F test that the Source reaction by role is zero, in the model without content.
- Nested content test (H3c): the joint Wald F test of all content terms by role, in the model with the Source reaction; for Drift at Post-reaction also the walk-forward gain in pinball loss of the main model over the one without Shock statements.
- H3d and H3e: for each role, the aligned shock, the sum of the Event's shocks with the sign the matrix predicts for that role; H3d tests one-sided that Transfer along it grows with the Supplier's Dependency (percent of revenue), with the Customer's (0.25 to 1), and, for Supply shocks reaching Customers, with specific inputs; H3e tests one-sided that Drift follows it.
- H3e's economic check: equally weighted calendar-time portfolios, long the Targets whose aligned shocks sum above zero and short those below, held from the session after the Announcement window for 5 and 20 sessions, on days with at least five positions a side; the intercept on the five factors and momentum with Newey-West errors, before and after half the effective spread at each end of a position (Abdi and Ranaldo 2017, monthly, the month before; `disprop.drift_portfolios`).
- H2a and H2b: the Source reaction on its shocks, SUE, the revenue surprise, guidance changes (each winsorized at 1% and 99%, with an indicator where unknown), size, beta and 60-session idiosyncratic volatility, with the Source's SIC three-digit industry by quarter absorbed and errors clustered by Day 0 and by Source; H2a is the joint Wald test of the shocks, H2b a one-sided test, on the size of the reaction, that new and changed statements weigh more than reiterated ones (log of one plus their summed magnitude weights).
- HL: the interaction of each role's aligned shock with the Final holdout, one-sided for a weaker effect, and jointly.
- Re-identification: the same interaction with whether the Research model named the Source of the masked disclosure, on a fixed tenth of the Event disclosures (`reidentifications`).
- Placebos, each compared by the joint content test: 100 Rewired placebos (each Link's `b` end exchanged with another of its type, every firm keeping its number of Links of each type and side, ten swaps a Link, seeds 1 to 100), the shocks alone, which the Control pairs carry, and one Pseudo-Event per Event (a random session of its year at least 10 sessions from any of its Source's Events, the window's length kept, seed 20261220); the content effects must vanish on each.
- Robustness: Transfer over Day 0 and +1; size terciles; stocks below $5 included; Targets and control firms with news of their own in the Announcement window removed, an 8-K or 6-K of any item the market could first react to inside it (`own_filing`), and, for windows from 29 April 2026, a headline about them (`own_headline`, ADR-0026); four-digit SIC industries; realized and forward-looking statements alone; each shock as its sign alone.

## Predictive track

### Forecasts

- Targets: the 5, 10, 25, 50, 75, 90 and 95% quantiles of each outcome at each Prediction moment (spec 4.4): the Source reaction and Transfer before the Event and at the Release moment, and Drift over 5 and 20 sessions at Post-reaction.
- Rows (`disprop.forecast.rows`): one per Event for the Source reaction and one per Event, Target and role for Transfer and Drift, each with its outcome and a qualified firm; Targets with an Event of their own in the window are left out of Transfer and flagged for Drift; Pre-event forecasts exist for scheduled releases, and only for Links evidenced before the cutoff, and Release forecasts for Events with Filing lag zero.
- A forecast is dated by the session it is made for: Day 0, or at Post-reaction the last session of the Announcement window.
- Features: the groups of spec 11.2 that the Prediction moment knows, numbers as they are, categories as one indicator per value, ordered Link attributes as ranks, missing values as missing; content as the components of the signed intensities, net statements per Channel, Scope and timing by magnitude and by novel or reiterated, with counts, Tone per Channel, SUE, revenue surprise and guidance changes (`disprop.forecast.content`).
- Past reactions and past Transfer are means over the last eight earlier Events whose Announcement window closed before the cutoff (`disprop.forecast.past_outcomes`).

### Models

- Every model forecasts its outcome in units of the forecast firm's Typical move before the Event, or the fitting rows' median where it is unknown, and is scored in returns.
  The Typical move is the mean absolute market-model abnormal return over the firm's one-session returns, a return's weight halving with every 20 that follow it, unknown before 40 of them (`disprop.forecast.features`).
- LightGBM quantile regression, one booster per level (main).
- Linear twin: quantile regression with a smoothed pinball loss (He et al. 2023) and a ridge penalty, on the firms' state, the regime, the Link, the surprise measures and the theory's interactions alone: each Sign matrix shock by role, by each side's Dependency and, for Supply shocks reaching Customers, by specific inputs; on at most 300,000 rows drawn at random.
- Baselines, each with its training residuals' quantiles: zero in units of the firm's Typical move, called the volatility baseline; for Transfer, the mean Transfer from the Source to the Target's SIC three-digit industry over its last eight Events there; for Drift, the Source reaction times the two firms' return correlation (`disprop.forecast.models`, `disprop.forecast.readings`).
- Content representations swapped into the main model on the same rows: none, or FinBERT's tone in place of the Shock statements; both keep SUE, the revenue surprise and guidance changes.
- Baseline networks swapped into the main model on the same rows, in place of everything that only the extracted Links know (role, attributes, evidence, mentions, the Target's Links and past Transfer): the industry code, product similarity, return correlation, and all three.
- Feature representations swapped into the main model (H4d, `disprop.forecast.representations`): the features themselves; the Latent values of an autoencoder; as many principal components.
  Both compressions read every feature column scaled alike: the normal scores of its ranks among the fitting rows, to unit variance, held within five standard deviations, a missing value at the mean with an indicator column.
  They are fitted on the rows their LightGBM is fitted on, at most 300,000 drawn at random, and never on an outcome.
- The autoencoder (`disprop.forecast.autoencoder`): fully connected layers of 512 and 256 units to the Latent values and mirrored back, GELU and a dropout of a tenth of the units between them, least squared error, 6,000 updates of 1,024 rows by AdamW under a one-cycle schedule peaking at 0.008, seed 0; only its encoder is used afterwards, with its weights fixed.
- Crossing quantiles are rearranged by sorting.

### Walk-forward evaluation

- Each year from 2020, 2024 through October, is forecast by models trained on earlier Events in expanding windows of at least three years (`disprop.forecast.walkforward`); the Final holdout is forecast the same way, by models trained before November 2024.
- Within a fold the training period's last 12 months calibrate the ranges, the model is fitted on everything before them, and its settings are chosen by the pinball loss of the returns, averaged over the seven levels and within each session first, on the last year fitted, after fitting on the years before that; 20 sessions separate fitting, tuning, calibration and test.
- Tuning budget: twelve trials for every LightGBM forecaster, the same twelve settings, and for the linear twin twelve ridge penalties from 0.00001 to 3.2 in equal steps of their logarithm; a compressed one's trials also draw the number of Latent values or components, three trials each of 8, 16, 32 and 64, but at most half the scaled columns.
  In each trial every level's boosting stops after 50 rounds without a lower loss, in units of the Typical move, on the tuning year, at most 1,000, and the final fit keeps the numbers of rounds found.

### Calibration

- Conformalized quantile regression of the 50, 80, 90 and 95% ranges (from the 25-75, 10-90 and 5-95% quantile ranges), in units of the Typical move, separately per Calibration group, the cross of VIX tercile, Event class, size tercile and role; VIX terciles are those of the sessions the fold's model was fitted on; a group with fewer than 50 calibration scores takes the pooled correction.
- Online adaptation: dynamically tuned adaptive conformal inference per group (Gibbs and Candès 2024, Algorithm 2), step sizes 0.001 to 0.128 doubling, mixing 1/1000 and learning rate set for intervals of 500 forecasts, each forecast learnt from only once its outcome has resolved in an earlier session; a level that would widen a range without bound takes the largest calibration score.

### Scores and tests

- Scores: pinball loss, interval width, interval score (Gneiting and Raftery 2007) and coverage at 50, 80, 90 and 95% per Calibration group and year.
- The unit of every test is a session, not a forecast, since forecasts made for one session share its news: a loss is averaged within each session first, as Gu, Kelly and Xiu (2020) average stocks' errors, and a mean loss is the mean over sessions (`disprop.forecast.comparison`).
- Forecast comparisons (H4b, H4d): Diebold-Mariano with the Harvey-Leybourne-Newbold correction, two-sided, the variance counting the autocovariances of outcomes that overlap (1 session for the Source reaction and Transfer, 5 and 20 for Drift), and the Model Confidence Set at 90% with a stationary bootstrap of 1,000 draws whose mean block is the square root of the number of sessions.
- H4d is decided on the pinball loss of Transfer at the Release moment over the walk-forward years, the autoencoder's forecaster against the one on the features, at the 5% level; the other outcomes and moments, the interval scores of the 80% and 95% ranges, principal components, the volatility baseline and four other seeds of the autoencoder (1 to 4, the primary task only, with the settings already chosen) are reported beside it and decide nothing.
- Coverage (H4a): the misses beyond the nominal share, summed by session, against their long-run standard error, never below that of independent forecasts; independence as whether a session's share of misses follows that of the latest session whose outcomes were known by then; and both together (`disprop.forecast.evaluation.session_coverage_test`), per Calibration group.
- Portfolio coverage (H4c): from the second test year on, each session's range of the day's Event impact on 100 random, 100 single-sector and one index-like portfolio a year, from the main model's Release forecasts and 1,000 draws of whole earlier days' errors in the same VIX tercile, a different firm's for each holding (`disprop.forecast.portfolio_coverage`); tested per family by session, with the share of portfolios that Kupiec's and Christoffersen's joint test rejects on their own beside it.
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
| Typical move | Half-life of 20 one-session returns; at least 40 of them |
| Boosting rounds | Per level by early stopping on the tuning year, at most 1,000, patience 50 |
| Latent values and principal components | 8, 16, 32 or 64, three trials each, every number with every leaf size once |
| Past reactions and Transfer | The last eight Events |
| Minimum calibration scores per group | 50, else the pooled scores |
| Control pair candidates | Five ranked, the first three that qualify used |
| False-discovery rate | 5% (Benjamini-Hochberg) |
| Rewired placebos | 100, ten swaps a Link |
| Fewest Events stating a term | 30 |
| Linear twin's penalties | Twelve, 0.00001 to 3.2 |
| Portfolio draws | 1,000 a portfolio and session |
| Pseudo-Events | One per Event, at least 10 sessions from its Source's Events |
| Model Confidence Set | 90%, stationary bootstrap, 1,000 draws |

## To settle before the freeze

- The settings proposed with ADR-0027 and ADR-0028, the twin's penalties among them, which stand unless changed before the tag; LightGBM's twelve have held against a wider search (thesis notes, chapter 7).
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
- 27 and 28 December 2026: abnormal returns of company-days from 2017 to October 2024 that lie outside the company's own Announcement windows were forecast with the walk-forward code, to compare units and LightGBM settings; no Event, Link or content was joined and no return of the Final holdout's period was read.
  It decided the unit: the Typical move, in which the models lost less in every test year than in the 60-session standard deviation planned before.
  It kept LightGBM's twelve settings: choosing among up to 24 others as well changed the loss of the year after the tuning year by 0.05% at most (thesis notes, chapter 7).
