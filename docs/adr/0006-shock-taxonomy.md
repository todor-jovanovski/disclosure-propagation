# Disclosure content is typed with a fixed, theory-driven taxonomy

Each Event's content becomes a Shock card holding multi-label Shock statements typed by eleven Channels, Quantity direction, Tone, Scope, timing, Novelty and magnitude, each backed by a verbatim quote.
Quantity direction (how the Channel's quantity moves) is separate from Tone (whether that is good for the Source) because propagation depends on the quantity, while for Channels such as Investment the same movement can be good or bad for the Source.
The taxonomy is fixed before testing rather than learned from the data, so that the Sign matrix of predicted Transfer signs per Channel, Quantity direction, Scope and Target role can be pre-registered and the core claim is falsifiable; cells without a theoretical prediction are tested two-sided and reported as exploratory, and cells predicting no effect are tested for equivalence.
Novelty relative to the Source's earlier statements, since its previous scheduled release, substitutes for the unavailable analyst consensus; a span rather than one previous disclosure, because a full release often follows a preliminary one that carried no guidance.

## Considered Options

- Sentiment only (as in Inoue and Todo): kept as a baseline representation; it cannot separate competitive effects from contagion.
- Learned topics or raw text embeddings: kept as a comparison representation for prediction, but they cannot carry pre-registered sign hypotheses.
- Zhang's (2026) eight categories: adapted; guidance became the timing field, management folded into Idiosyncratic, and Input cost, Financial condition, Corporate control and Reporting integrity were added for their documented propagation evidence.

## Consequences

Material Events cover only the item-defined kinds of [ADR-0002](0002-event-scope.md), so Shock statements come mostly from Earnings Events; classifying materiality across all candidate items, which would populate Corporate control and Regulation from unscheduled filings, is deferred by [ADR-0022](0022-lean-scope.md).
Fields that prove ambiguous on the Gold set are coarsened before the full corpus runs, as [ADR-0012](0012-gold-set.md) prescribes.
