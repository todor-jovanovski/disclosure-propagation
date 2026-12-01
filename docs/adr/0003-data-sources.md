---
status: accepted
---

# Data sources: SEC EDGAR, Sharadar Prices with 10 years of history, and Alpaca's free consolidated feed

The data must fit a budget of about $30 per month, so every source is free except Sharadar Prices with 10 years of history at $19 per month (see [feasibility review](../research/feasibility-review.md)).
SEC EDGAR supplies disclosures, acceptance timestamps, filer SIC codes from filing headers, XBRL financial data including cover-page share counts, Form 13F data sets and co-search logs; XBRL and 13F replace commercial fundamentals, market capitalization and holdings.
Sharadar Prices supplies survivorship-free daily prices from December 2016, SPY, corporate actions, historical S&P 500 membership, and a securities master that maps tickers and permatickers to CIKs for every security ever listed.
Alpaca's free Basic plan supplies consolidated (SIP) quotes, trades and minute bars including extended hours from 2016, withholding only the latest 15 minutes, so Narrow windows keep quote midpoints.
Fama-French factors, FRED, BEA input-output tables and the Harmonized System complete the set.
The product-similarity baseline replicates the Hoberg and Phillips TNIC method on 10-K business descriptions, because their distributed data is keyed by Compustat gvkey, which cannot be mapped to CIK without paid data, and is not lagged to filing dates.

## Considered Options

- Sharadar Bundle with full history plus Massive Stocks Advanced, the original scope assumption at about $240 per month: over budget, and Massive's individual terms require deleting its data within 30 days after a plan ends and forbid using it to train machine-learning models without permission.
- Sharadar Prices with full history ($39 per month or $299 per year): restores Events from 2005 and walk-forward evaluation from 2008, with intraday data still from 2016, but exceeds the budget; it is the upgrade path.
- Sharadar Bundle with 5 years of history ($29 per month): adds fundamentals and holdings but starts in December 2021, leaving too little history before the Final holdout.
- One-time intraday bar archives (MarketParquet at $79, FirstRate Data at about $500): perpetual licenses, but no quotes, no dividends and ticker-only identifiers.
- Free daily prices only: survivorship bias and no historical mapping from tickers to CIKs.

## Consequences

Events start in 2018 and Links are warmed up from 2016 filings (see [ADR-0007](0007-evaluation-splits.md)), so intraday data covers the whole sample.
Some delisted stocks have no intraday history at Alpaca, and their windows fall back to daily.
Live intraday prices are delayed by 15 minutes, because real-time consolidated data costs $99 per month at Alpaca.
Price data is read through a provider interface, so the upgrade to full history or a later swap to display-licensed feeds (see [ADR-0018](0018-personal-deployment.md)) stays away from research code.
Both licenses cover personal, non-commercial use only: neither the data nor reproducible derivatives may be shared, Sharadar's terms forbid publishing evaluations of its data quality, and Sharadar data must be deleted within 30 days after the subscription ends.
