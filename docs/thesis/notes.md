# Thesis notes

Running notes for writing the thesis, appended during implementation.
Each note is dated and filed under the chapter it serves, following the outline in [spec section 19](../spec.md#19-thesis-outline).
Record design decisions with their reasons, numbers worth reporting, surprising facts about the data, approaches that failed and why, figure ideas and references.

## 1. Introduction

- 2026-12-05: Scope history, useful for describing the approach: a full design (archived in `docs/archive/full-design-spec.md`), then a fit to a budget of about $30 per month, then the lean scope under completion speed, free data and one low-end GPU (ADR-0022). The core claim, that disclosure content decides how a shock spreads along links, survived every cut.

## 2. Background

- 2026-12-05: The literature map is in `docs/research/scope.md`. Chapter 9's delivery section needs calm technology (Weiser and Brown 1996) and work on notification interruptibility and receptivity, still to be collected.

## 3. Data and point-in-time engineering

- 2026-12-05: All data is free. Alpaca's free plan has consolidated daily bars from 2016 including stocks later delisted, but no list of historical symbols (Alpaca community forum, December 2025), so tickers come from XBRL cover pages, archived SEC ticker files and Form 25 notices.
- 2026-12-05: Cover-page trading symbols and their Inline XBRL tags became mandatory for fiscal periods ending on or after 15 June 2019 (large accelerated filers), 2020 (accelerated filers) and 2021 (all others), under SEC Release 33-10618. Before that, symbols are tagged only voluntarily, which is the source of the survivorship gap to measure.
- 2026-12-05: Alpaca's bars take an `adjustment` parameter (`raw`, `split`, `dividend`, `all`); returns use `all`.

## 4. Measuring the company network (RQ1)

- 2026-12-05: The Gold set pre-fill uses Qwen3 because its undocumented cutoff rules it out as a Research model, so no candidate is graded against labels anchored on its own output; 20% of items are labeled blind to measure anchoring (ADR-0012).
- 2026-12-05: Recall in annual reports is pooled: relationships found by the Research model, the pre-fill model and the author's review, the standard pooling approach of information-retrieval evaluation.

## 5. Typing disclosure content (RQ2)

- 2026-12-05: Reported figures at Release come from the press release itself, because 8-K earnings exhibits carry no XBRL financial statements; the 10-Q or 10-K filed weeks later supplies the XBRL facts that check them automatically.

## 6. Propagation (RQ3)

## 7. Forecasting calibrated impact (RQ4)

- 2026-12-05: With Events from 2017 and at least three training years, walk-forward testing starts in 2020, so the COVID crash and the 2022 drawdown are both out-of-sample years for calibration.

## 8. Lookahead and robustness

- 2026-12-05: gpt-oss-20b and gpt-oss-120b have a June 2024 training cutoff and Gemma 3 an August 2024 cutoff, so the Final holdout starts in November 2024 and holds about two years of lookahead-free Events by the end of 2026.

## 9. The system

- 2026-12-05: Course components: the mobile app is the Smart Mobile Applications project, context-aware delivery the Ambient Intelligence project, and the Predictive track with calibration the Applied Machine Learning project (spec 1.3).
- 2026-12-05: Compute facts checked: free hosted model tiers are far too small (about 20 requests a day on Gemini's free tier, 200,000 tokens a day for gpt-oss-120b on Groq's); gpt-oss-20b runs at about 8 tokens per second on an Apple M3 with 16 GB (Ollama, August 2026); Kaggle offers about 30 free GPU-hours a week on two T4s. The whole language-model workload is about 1 billion input tokens, a few days on one low-end GPU.

## 10. Discussion, limitations and future work

- 2026-12-05: Deferred items and their extension points are in `docs/future-work.md`; the limitations list is in spec section 20.

## Figures to make

- The pipeline from a filing to the phone.
- Network coverage over time, by Link type and by which firm disclosed the Link.
- Coverage of the ticker map for delisted firms by year.
- Calibration per Calibration group over time, through 2020 and 2022.
- Delivery decisions on a timeline during the field study.

## Numbers to report

Filled in during implementation.
