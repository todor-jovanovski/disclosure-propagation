# Walk-forward evaluation from 2020 with a single-use Final holdout after the Training cutoff

The sample covers Events from January 2017, the first full year whose Events have a complete 250-day beta estimation window inside Alpaca's free price history, which starts in 2016 (see [ADR-0003](0003-data-sources.md)), with Links warmed up from annual reports accepted from 2015.
Models are evaluated walk-forward by year from 2020 with expanding training windows of at least three years, tuning on the last training year and a 20-trading-day embargo, so that the 2020 crash and 2022 are predicted by models that never saw them.
Events from the Training cutoff plus three months onward (November 2024, see [ADR-0011](0011-research-models.md)) form the Final holdout, the only period in which no Research model can know outcomes; it is opened exactly once, after hypotheses, the Sign matrix and metrics are frozen.

## Consequences

The Final holdout cannot be reused for model selection; any change after opening it must be reported as post hoc.
Comparing walk-forward results before the Training cutoff with the Final holdout is the primary test for lookahead contamination.
The 2008 crisis lies outside the sample; Sharadar's full-history tier, the upgrade path, would restore a January 2005 start, the first full year of the August 2004 Form 8-K regime.
