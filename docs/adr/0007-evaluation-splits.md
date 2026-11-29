# Walk-forward evaluation with a single-use Final holdout after the Training cutoff

The sample covers Events from January 2005, the first full year of the August 2004 Form 8-K regime, with Links warmed up from 2003 filings.
Models are evaluated walk-forward by year from 2008 with expanding training windows, tuning on the last training year and a 20-trading-day embargo, so that 2008, 2020 and 2022 are predicted by models that never saw them.
Events from the Training cutoff plus three months onward form the Final holdout, the only period in which no Research model can know outcomes (see [ADR-0011](0011-research-models.md)); it is opened exactly once, after hypotheses, the Sign matrix and metrics are frozen in the spec.

## Consequences

The Final holdout cannot be reused for model selection; any change after opening it must be reported as post hoc.
Comparing walk-forward results before the Training cutoff with the Final holdout is the primary test for lookahead contamination.
