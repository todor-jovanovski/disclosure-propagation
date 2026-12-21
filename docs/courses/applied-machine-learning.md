# Applied Machine Learning: calibrated forecasts of disclosure impact

Status: in progress; the third course component, with the feature tables that hold no outcome and the whole modelling and evaluation machinery built and tested on synthetic data, waiting for the Research model's runs and the Pre-registration tag.
This component is part of the thesis system ([spec 1.3](../spec.md#13-course-components), sections 11 and 12); this document describes it on its own, and the course presentation and demo are built from it.

## Problem

When a company discloses, how much will each linked firm's stock move, and how sure can we be?
Point forecasts of such noisy quantities mislead, so the task is to forecast honest ranges whose coverage holds across market regimes.

## What it does

- Builds features from the thesis tables: Target and Source characteristics, Shock card content, Link attributes, prices at each Prediction moment, and the market regime.
- Forecasts quantiles of Transfer and Drift with gradient-boosted quantile regression (LightGBM), against a linear quantile twin and three baselines.
- Calibrates them with conformalized quantile regression per Calibration group, updated online with dynamically tuned adaptive conformal inference, which weights a grid of step sizes by their recent loss instead of fixing one.
- Explains each forecast with TreeSHAP attributions.
- Ablations: baseline networks in place of the extracted one, and no content, sentiment only, or the taxonomy.

## Evaluation

- Walk-forward by year from 2020, and a single-use Final holdout from November 2024.
- Pinball loss, interval score, coverage per Calibration group with Kupiec and Christoffersen tests, Diebold-Mariano tests and the Model Confidence Set.

## Boundaries

- Code: `src/disprop/forecast/`.
- Input: the frozen thesis tables.
- Output: model registry entries that the API serves.

## Deliverables

- A presentation and document built from this file, with results and a live demo of a forecast and its attributions in the app.

## Status

- [x] Feature tables without outcomes: company and market regime features by session, and Event features once Events exist (`src/disprop/forecast/features.py`, spec 11.2)
- [ ] Shock card, Link and pair features, after the Research model's runs; past reactions and past Transfer, after the Pre-registration tag
- [x] The ablations' other inputs: FinBERT tone of each Event disclosure (`finbert_tone`, the sentiment representation; the development corpus's 789 disclosures rated) and the product-similarity network by month (`product_similarity`), beside the return-correlation partners
- [x] Models behind one quantile interface and registry: LightGBM with the pinball loss, its linear quantile twin, and location-scale baselines (`models.py`)
- [x] Calibration: rearrangement, Mondrian conformalized quantile regression with a pooled fallback, and DtACI online per Calibration group, learning from a forecast only once it resolves (`conformal.py`)
- [x] Walk-forward folds with a 20-session embargo, tuning on the last fitted year and 12 held-out calibration months; on synthetic data the 50, 80 and 95% ranges cover within two points of nominal out of sample (`walkforward.py`)
- [x] Scores and tests: pinball loss, interval score, Kupiec and Christoffersen, Diebold-Mariano with the Harvey-Leybourne-Newbold correction, the Model Confidence Set (`evaluation.py`)
- [x] Portfolio ranges by a joint bootstrap of whole Events, and random, sector and index-like synthetic portfolios (`portfolio.py`)
- [ ] TreeSHAP attributions and the API's model registry entries
- [ ] Runs: walk-forward evaluation and ablations once outcomes may join Events, then the Final holdout
