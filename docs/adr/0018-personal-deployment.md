# The app is deployed for its author only, structured so a public release is a swap rather than a rebuild

The app serves a single authenticated user until the author has evaluated its value; the thesis demo is presented by the author.
The personal-use licenses of the data (Alpaca, Alpha Vantage and Finnhub) forbid making their data or reproducible derivatives available to others, and portfolio-specific analysis for other users may move toward personalized investment advice, so a public release requires commercial data licenses and a legal review, both decisions for the author.
Multi-user features (sign-up, tenant isolation, billing) are not built now; the data-provider abstraction from [ADR-0003](0003-data-sources.md) keeps the later swap to display-licensed feeds away from research code.

## Consequences

Screens lead with derived outputs and EDGAR content and use raw prices only where needed, which keeps the future license swap small.
Product language speaks of Expected impact, Impact ranges, upside, downside and exposure, never of buying, selling or price targets.
Drift forecasts are always shown next to their Impact range, so an expected impact that is small relative to its range is visibly not an exploitable signal.
Examiners cannot install the app themselves unless the data vendors agree in writing.
