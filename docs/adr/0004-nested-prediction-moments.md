# Predictions are made at three nested Prediction moments

Every forecast is made at one of three Prediction moments (Pre-event, Release, Post-reaction), each adding information to the previous one, and may only use information timestamped before it.
The nesting is the identification strategy for the core claim: Release adds disclosure content to what was known before the Event, and Post-reaction adds the market's reaction to the Source, so comparing models with and without content at Post-reaction shows whether the type of shock still matters for Drift once the reaction is known.
For Transfer, which happens alongside the Source's reaction, the Explanatory track tests the same question by controlling for that reaction.

## Consequences

Timestamps are first-class in the data model, because every input must be provably available at its Prediction moment.
The Early reaction moment, after the Source's first minutes of trading, is deferred with intraday windows by [ADR-0022](0022-lean-scope.md); it slots between Release and Post-reaction when restored.
