# Predictions are made at four nested Prediction moments

Every forecast is made at one of four Prediction moments (Pre-event, Release, Early reaction, Post-reaction), each adding information to the previous one, and may only use information timestamped before it.
The nesting is the identification strategy for the core claim: comparing models with and without disclosure content at Early reaction and Post-reaction shows whether the type of shock matters once the market's own reaction to the Source is known, which no single-moment design can separate.

## Consequences

Timestamps are first-class in the data model, because every input must be provably available at its Prediction moment.
Early reaction is the only moment that depends on intraday data, which Alpaca's free consolidated feed supplies for the whole sample (see [ADR-0003](0003-data-sources.md)); without intraday data it would be removed and the other three would remain.
