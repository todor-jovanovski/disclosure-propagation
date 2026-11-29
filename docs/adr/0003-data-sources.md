---
status: proposed
---

# Data sources chosen for research quality, cost reviewed after the spec

Scope decisions assume the best available data; affordability is reviewed once the spec is complete (see [feasibility review](../research/feasibility-review.md)).
SEC EDGAR is the primary source for disclosures, filing timestamps, XBRL financial data, 13F holdings and co-search logs.
Sharadar's full-history Bundle supplies survivorship-free daily prices, the historical universe, identifiers, corporate actions and as-reported fundamentals.
An intraday vendor with trades and quotes, including extended hours and delisted stocks, supplies narrow-window prices, with Massive Advanced as the reference choice because it is the only surveyed option with quote history from 2003.
Fama-French factors, FRED, BEA input-output tables and the Harmonized System complete the set.
The product-similarity baseline replicates the Hoberg and Phillips TNIC method on 10-K business descriptions, because their distributed data is keyed by Compustat gvkey, which cannot be mapped to CIK without paid data, and is not lagged to filing dates.

## Consequences

If the feasibility review downgrades a paid source, the fallbacks are Sharadar Prices only (rebuilding fundamentals, market capitalization and 13F holdings from SEC data) and daily windows only, with the research costs listed in the feasibility review.
