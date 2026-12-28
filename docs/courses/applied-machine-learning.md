# Applied Machine Learning: calibrated forecasts of disclosure impact, with and without an autoencoder

Status: in progress; the third course component, built and tested on synthetic data from the feature tables to the final comparison, and waiting for the Research model's runs and the Pre-registration tag.
This component is part of the thesis system ([spec 1.3](../spec.md#13-course-components), sections 11 and 12); this document describes it on its own, and the course presentation and demo are built from it.

## Problem

When a company discloses, how much will each linked firm's stock move, and how sure can we be?
Point forecasts of such noisy quantities mislead, so the task is to forecast honest ranges whose coverage holds across market regimes.

The professor approved the project in December 2026 and added a question: does LightGBM forecast better from the features themselves, or from the few values into which a pretrained autoencoder compresses them?

## What it does

- Builds features from the thesis tables: Target and Source characteristics, Shock card content, Link attributes, prices at each Prediction moment, and the market regime.
- Forecasts quantiles of the Source reaction, Transfer and Drift with gradient-boosted quantile regression (LightGBM), against a linear quantile twin and three baselines.
- Compresses the same features with a pretrained autoencoder, trains LightGBM on the compressed values, and compares the two.
- Calibrates every version with conformalized quantile regression per Calibration group, updated online with dynamically tuned adaptive conformal inference, which weights a grid of step sizes by their recent loss instead of fixing one.
- Explains each forecast with TreeSHAP attributions.
- Ablations: baseline networks in place of the extracted one, and no content, sentiment only, or the taxonomy.

## With and without the autoencoder

| Version | What LightGBM reads |
|---|---|
| Features | The feature groups of [spec 11.2](../spec.md#112-features): 495 columns for Transfer at the Release moment, 403 of them content, and 28 to 498 for the other outcomes and moments |
| Autoencoder | 8, 16, 32 or 64 Latent values from the encoder |
| Principal components | As many linear combinations, to tell what the autoencoder adds from what compressing costs |
| Volatility alone | No LightGBM: one distribution scaled by the firm's Typical move, to show what learning adds at all |

For each test year:

1. The autoencoder is pretrained on the earlier years' feature rows, without any outcome.
   It scales each column by the normal scores of its ranks and learns to return its input through layers of 512 and 256 units and the Latent values, with dropout so that it learns what later Events share rather than the ones it has seen.
2. It is frozen, and its encoder compresses every row.
3. LightGBM trains on the Latent values as it does on the features: the same rows, the same twelve settings to choose from on the last training year, the same early stopping, the same unit, each firm's Typical move before the Event: its mean absolute abnormal return of a day, recent days weighing more.
4. Both versions forecast the year, their ranges are calibrated alike, and each forecast is scored once its outcome is known.

The comparison is decided on one number fixed in advance ([Pre-registration](../preregistration.md), H4d): the pinball loss of Transfer at the Release moment, averaged within each session and tested with a two-sided Diebold-Mariano test.
The reasons behind the design are in [ADR-0027](../adr/0027-autoencoder-comparison.md).

## Evaluation

- Walk-forward by year from 2020, and a single-use Final holdout from November 2024 through October 2026, which stays closed until the tag `final-holdout` opens it.
- Pinball loss, interval score, and coverage per Calibration group with tests by session; Diebold-Mariano tests and the Model Confidence Set.

## Running it

Everything runs on a CPU, from the tables the Research model's runs leave, once the Pre-registration is tagged ([docs/gpu-run.md](../gpu-run.md#after-the-freeze-the-hypotheses-and-the-forecasts) gives the order and the times):

```sh
uv sync --extra autoencoder
export DISPROP_CORPUS=full
uv run disprop forecast compare --task release-transfer  # the comparison the project is decided on
uv run disprop forecast compare                          # every other outcome and moment
uv run disprop forecast ablate                           # the ablations, the twin, the baselines, the portfolios
uv run disprop forecast report > comparison.md           # the report again, at any time
```

The report holds the verdict on every outcome, the losses, ranges and coverage of each version, the differences by year, market regime, size and role, how much of each feature group the compressions keep, the settings chosen, and the code and data behind it all.

## Boundaries

- Code: `src/disprop/forecast/`.
- Input: the frozen thesis tables.
- Output: the comparison report, and forecasters that the API serves.

## Deliverables

- A document (Word and PDF) and a presentation with speaker notes, built from this file by scripts beside them in the author's `data/courses/`, with marked places for the results.
- A live demo of a forecast and its attributions in the app.

## Status

- [x] Feature tables without outcomes: company and market regime features by session, and Event features once Events exist (`features.py`, spec 11.2)
- [x] Content and pair features, which run on the Research model's outputs, and past reactions and Transfer, which wait for the Pre-registration tag (`content.py`, `pair_features.py`, `past_outcomes.py`)
- [x] The ablations' other inputs: FinBERT tone of each Event disclosure (`finbert_tone`, the sentiment representation; the development corpus's 789 disclosures rated) and the product-similarity network by month (`product_similarity`), beside the return-correlation partners
- [x] Models behind one quantile interface: LightGBM with the pinball loss, its linear quantile twin, and location-scale baselines (`models.py`)
- [x] Feature representations: the pretrained autoencoder and principal components, behind an interface that takes no outcome (`representations.py`, `autoencoder.py`), joined to LightGBM with an equal tuning budget (`forecasters.py`)
- [x] Calibration: rearrangement, Mondrian conformalized quantile regression with a pooled fallback, and DtACI online per Calibration group, learning from a forecast only once it resolves (`conformal.py`)
- [x] Walk-forward folds with a 20-session embargo, tuning on the last fitted year and 12 held-out calibration months (`walkforward.py`), run as resumable pipeline steps (`forecasts.py`)
- [x] Scores and tests by session, the comparison of the versions and its report (`evaluation.py`, `comparison.py`, `report.py`)
- [x] Portfolio ranges by a joint bootstrap of whole Events, and random, sector and index-like synthetic portfolios (`portfolio.py`)
- [x] The linear twin, the other baselines, and the content and network ablations as forecasters on the same rows (`readings.py`, `forecasters.py`), with a report of their own (`disprop forecast ablate`)
- [x] TreeSHAP attributions of every forecast and each feature's importance (`attributions.py`)
- [x] Portfolio ranges' coverage on the synthetic families (`portfolio_coverage.py`)
- [x] The product's models, live forecasts and the Prospective forecast log (`product.py`, `prospective.py`), served by the API with their attributions and Track record
- [x] Document and presentation, but for the results
- [ ] Runs: the comparison, the baselines and the ablations once outcomes may join Events, then the Final holdout
