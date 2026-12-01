# Walk-forward evaluation with a single-use Final holdout after the Training cutoff

The sample covers Events from January 2018, the first full year whose Events have a complete 250-day beta estimation window inside Sharadar's 10-year price history (see [ADR-0003](0003-data-sources.md)), with Links warmed up from 2016 filings.
Models are evaluated walk-forward by year from 2021 with expanding training windows of at least three years, tuning on the last training year and a 20-trading-day embargo, so that 2022 is predicted by models that never saw it.
Events from the Training cutoff plus three months onward form the Final holdout, the only period in which no Research model can know outcomes (see [ADR-0011](0011-research-models.md)); it is opened exactly once, after hypotheses, the Sign matrix and metrics are frozen in the spec.

## Consequences

The Final holdout cannot be reused for model selection; any change after opening it must be reported as post hoc.
Comparing walk-forward results before the Training cutoff with the Final holdout is the primary test for lookahead contamination.
The 2008 crisis lies outside the sample and 2020 appears only in training; Sharadar's full-history tier would restore a January 2005 start, the first full year of the August 2004 Form 8-K regime, and walk-forward evaluation from 2008.
