---
status: accepted
---

# Data sources: free only - SEC EDGAR and XBRL, Alpaca's free plan, and free calendar tiers

Every data source is free ([ADR-0022](0022-lean-scope.md)).
SEC EDGAR supplies disclosures, acceptance timestamps, company names with former names, Exhibit 21 subsidiaries and Form 25 delisting notices; SEC XBRL data supplies quarterly revenue and EPS, cover-page share counts, cover-page trading symbols and exchanges, and concentration facts.
SEC's Financial Statement Data Sets supply each XBRL filing's SIC code as of its filing date, one download per quarter instead of one request per filing header.
Alpaca's free Basic plan supplies consolidated daily bars from 2016, including stocks that were later delisted, and corporate actions.
Returns are computed from raw bars and each security's own corporate actions, because Alpaca's adjusted bars apply dividends by ticker: Cencora, queried under its later ticker COR, inherits the dividends CoreSite paid under COR before it, each a false return of 0.6-1.3%.
Alpaca has no list of historical symbols, so a point-in-time map from CIK to ticker is built from XBRL cover-page symbols, archived SEC ticker files and SEC's current ticker list, with listing end dates from Form 25 notices.
Fama-French factors and FRED complete the research data.
The product-similarity baseline replicates the Hoberg and Phillips TNIC method on 10-K business descriptions, because their distributed data is keyed by Compustat gvkey, which cannot be mapped to CIK without paid data, and is not lagged to filing dates.
Context feeds are shown in the app and never feed a model: Benzinga headlines through Alpaca (from 2015), Alpaca's indicative option quotes (from February 2024), and upcoming earnings dates with consensus estimates from the free tiers of Alpha Vantage and Finnhub; headlines also remove Targets with their own news on Day 0 in one robustness run.
Superseded in part by [ADR-0026](0026-headlines-and-own-news.md): Alpaca replaced Benzinga with fiscal.ai in November 2026 and removed Benzinga's archive, so headlines start on 29 April 2026, and the robustness run reads each firm's own filings for every Event.

## Considered Options

- Sharadar Prices ($19 per month for 10 years, $39 for full history): survivorship-complete prices and a securities master that maps tickers to CIKs, rejected by the free-data constraint; it is the upgrade path, restoring complete coverage of delisted stocks and, with full history, Events from 2005.
- Sharadar Bundle with full history plus Massive Stocks Advanced (about $240 per month): over any budget; Massive's individual terms also require deleting its data within 30 days after a plan ends and forbid training machine-learning models on it without permission.
- Free daily prices from Yahoo Finance or Stooq: no delisted stocks and no historical mapping to CIKs.
- One-time intraday bar archives (MarketParquet at $79, FirstRate Data at about $500): paid, without quotes or dividends, and keyed by ticker only.

## Consequences

Events start in 2017 and Links are warmed up from 2015 filings (see [ADR-0007](0007-evaluation-splits.md)).
Cover-page ticker tagging became mandatory between fiscal periods ending June 2019 and June 2021 (SEC Release 33-10618), so firms delisted earlier are found only through voluntary tagging and archived ticker files; the share recovered is measured and reported as a survivorship limitation.
Live prices in the app are delayed by 15 minutes, and the indicative option quotes are derived from, not taken from, exchange quotes.
Prices, headlines, option quotes and calendars are read through provider interfaces, so Sharadar or display-licensed feeds (see [ADR-0018](0018-personal-deployment.md)) replace them without touching research code.
All licenses cover personal, non-commercial use: neither the data nor reproducible derivatives may be shared.
