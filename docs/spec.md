# Spec: Disclosure Propagation

Status: scope locked on 5 December 2026 by [ADR-0022](adr/0022-lean-scope.md); implementation in progress.
Terms follow [CONTEXT.md](../CONTEXT.md), and the reasoning behind each decision is in [docs/adr](adr).
Deferred parts of the design are listed with their extension points in [docs/future-work.md](future-work.md), and the full design they come from is archived in [docs/archive/full-design-spec.md](archive/full-design-spec.md).
Where this spec and an ADR disagree, the ADR wins and this spec must be fixed.

## 1. Purpose

Title: *Does What a Company Discloses Shape How Its Suppliers, Customers and Competitors Are Repriced? Company Networks from SEC Filings and Calibrated Risk Forecasts.*

"Risk" in the title has the meaning of [ADR-0001](adr/0001-transfer-and-risk-not-alpha.md): the calibrated, two-sided spread of outcomes, favorable or unfavorable, not tradable profit and not only losses.

The thesis tests whether the content of a corporate disclosure, not only the Source's own price reaction, determines how its impact propagates to linked firms.
It delivers that impact as two-sided Expected impacts with calibrated Impact ranges, per holding and per portfolio, through a mobile app.
The primary claim concerns Transfer and calibrated impact, and Drift is a secondary hypothesis ([ADR-0001](adr/0001-transfer-and-risk-not-alpha.md)).

### 1.1 Research questions

- **RQ1 (measurement).**
  Can evidence-grounded extraction from SEC filings build an accurate, point-in-time, directed network of Supply and Competition links at universe scale?
  What does it capture that industry codes, product similarity and return correlation miss?
- **RQ2 (shock content).**
  Can a disclosure's shocks be typed by Channel, Quantity direction, Scope, timing and Novelty?
  Does that typing explain the Source's own reaction beyond the earnings surprise, the revenue surprise and the guidance change?
- **RQ3 (propagation).**
  Do disclosure shocks produce Transfer to linked firms beyond industry-wide movement, with sign and size governed by Channel, Scope, Target role, Dependency and Input specificity as the Sign matrix predicts?
  Does content still matter once the Source's own reaction is known?
- **RQ4 (calibrated impact).**
  Can Transfer and Drift be forecast at each Prediction moment as Impact ranges that keep their coverage in every Calibration group, including 2020, 2022 and the Final holdout?
  Can they be aggregated into portfolio-level Impact ranges and Hidden exposure?

### 1.2 Contribution

Typed propagation driven by disclosure content has so far been proposed only in simulation (Zhang 2026, arXiv 2607.10932).
LLM-built company networks have been measured without testing returns (arXiv 2607.15640).
This thesis joins measurement, content typing, propagation tests and calibrated forecasting on free data, judged on a lookahead-free Final holdout of about two years and on a prospective live test.

### 1.3 Course components

Three course projects are separable parts of the system, delivered in this order, each with its own code boundary, document and demo.

| Course | Component | Code | Document |
|---|---|---|---|
| Smart Mobile Applications | The cross-platform mobile app (16.1, 16.3) | `apps/mobile/` | [smart-mobile-applications.md](courses/smart-mobile-applications.md) |
| Ambient Intelligence | Context-aware delivery of updates (16.2) | `apps/mobile/src/ambient/` | [ambient-intelligence.md](courses/ambient-intelligence.md) |
| Applied Machine Learning | The Predictive track and calibration (11, 12) | `src/disprop/forecast/` | [applied-machine-learning.md](courses/applied-machine-learning.md) |

## 2. Scope

### 2.1 In scope

- Earnings Events from 8-K Item 2.02 and from foreign private issuers' 6-K releases of results or guidance, and Material Events of item-defined kinds ([ADR-0002](adr/0002-event-scope.md)).
- Daily Announcement windows.
- Supply and Competition links, direct Links only ([ADR-0005](adr/0005-link-types.md)).
- An Explanatory track and a Predictive track ([ADR-0013](adr/0013-two-modeling-tracks.md)).
- Portfolio aggregation: Baseline ranges, portfolio Impact ranges, Hidden exposure and the Network event calendar.
- A live pipeline and a single-user cross-platform mobile app with context-aware delivery and Context feeds ([ADR-0018](adr/0018-personal-deployment.md)).

### 2.2 Out of scope

- News, social media, earnings call transcripts and analyst consensus as model inputs; headlines, consensus estimates and Implied moves appear in the app only as Context feeds.
- Insider trades, activist stakes and securities offerings as Sources.
- Partnership, lender-borrower, technology, geographic, board-interlock and complementary-product links.
- Buy or sell signals, trading automation and portfolio optimization.
- Multi-user features, brokerage linking and public release.

### 2.3 Deferred

These are recorded with their value, cost and extension point in [docs/future-work.md](future-work.md):

- Intraday Narrow windows and the Early reaction moment.
- Exposure links with Market nodes, and Ownership links.
- Path patterns and the one-to-four-hop depth ablation.
- Identification of unnamed counterparties, including Inferred links.
- The ChronoBERT replication and the lookahead-propensity covariate.
- The second-family verifier, the Labeling panel and the frontier quality reference.
- Materiality classification of frequent 8-K items and of 6-K material events.
- Link updates from 10-Q filings, 8-K agreement items and Exhibit 10 contracts.
- The input-output, co-search and co-ownership baselines.
- The web app, including the Scenario explorer.
- Survivorship-complete paid prices and history before 2016.

## 3. Data

All data is free ([ADR-0003](adr/0003-data-sources.md)).

### 3.1 Sources

| Source | Content used | Coverage | Purpose |
|---|---|---|---|
| SEC EDGAR | 10-K, 20-F, 40-F, 8-K, 6-K and exhibits, including Exhibit 21; acceptance timestamps; company names with former names; Form 25 delisting notices; Form F-6 depositary registrations; the quarterly full index of disseminated filings; the monthly archive of the XBRL feed; filing index pages | Filings accepted from 2015; F-6 of any date | Events, Links, Shock cards, entity master, listing end dates, depositary ratios, checks of the bulk submissions file |
| SEC Financial Statement Data Sets | Each XBRL filing's SIC code as of its filing date, filer status, countries and acceptance time | Filings accepted from 2015 | Industry history, Universe exclusions |
| SEC XBRL data | Quarterly revenue and EPS; cover-page shares outstanding, trading symbols and exchanges; customer concentration facts with each customer as a member, named or anonymous, from the Financial Statement and Notes Data Sets | 2009 onward | Surprise measures, market capitalization, ticker history, H1 fundamentals, figure checks, an external check of Supply links |
| Alpaca Basic (free) | Consolidated raw daily bars, including stocks later delisted, and corporate actions (splits, dividends, spin-offs, mergers, renames); SPY; the asset list with each security's name | 2016 onward; names current | Returns, Universe filters, market capitalization with XBRL shares, telling funds and notes from shares |
| Kenneth French data library | Daily Fama-French five factors and momentum | Full period | Drift abnormal returns |
| FRED | VIX and rates | Full period | Regime conditioning |
| Alpaca Basic, Context feeds | News headlines from fiscal.ai (Benzinga's until November 2026, whose archive Alpaca removed); indicative option quotes | Headlines from 29 April 2026, options from February 2024 | Headlines and Implied moves in the app; the headline version of the news-day robustness run |
| Alpha Vantage and Finnhub free tiers, Context feeds | Upcoming earnings dates with consensus EPS and revenue estimates | Live | Scheduling the Pre-event moment and the Network event calendar in the app; consensus shown next to Reported figures |

The product-similarity baseline replicates the Hoberg and Phillips TNIC method on 10-K product descriptions, because their distributed data is keyed by Compustat gvkey and is not lagged to filing dates (5.7).
Context feeds never feed a model; headlines only remove Targets with their own headline in the Announcement window in one version of a robustness run, for windows from 29 April 2026 ([ADR-0026](adr/0026-headlines-and-own-news.md)).
A headline counts for a company only if its symbol was one of the company's tickers when it was published and its headline or summary names the company, since each article names one symbol of any market without its exchange.

### 3.2 Sample and Universe

- Events run from 2017-01-01 to the present, and Links are warmed up from annual reports accepted from 2015 ([ADR-0007](adr/0007-evaluation-splits.md)).
- Listed firms are operating companies with SEC filings whose shares trade on NYSE, Nasdaq or NYSE American, including ADRs of foreign private issuers.
- Blank-check companies (SIC 6770), funds, ETFs, closed-end funds and over-the-counter stocks are excluded.
- A company is listed only while it files with the SEC: a security still trading more than 400 days after its company's last filing carries a reused ticker and leaves the Universe.
- Listing periods come from a point-in-time ticker map built from XBRL cover-page symbols, archived SEC ticker files, SEC's current ticker list and, for a delisted company none of them names, the symbol its last annual report states, joined to Alpaca bars by symbol and date.
- The prices of a company that stopped reporting are asked for as of two weeks before its end as well, because SEC's file kept its ticker for years, when another company may trade under it, and those of a symbol that nobody had traded under when it was sighted as of its first session.
- A security's trades are Alpaca's answer to the query, without another company's trades strung before them, completed by the symbol's own trades where the answer is cut, and split wherever more than ten sessions pass without a trade; a company holds every such spell of a symbol during which it was listed with it and filed (`disprop.histories`, [ADR-0029](adr/0029-who-holds-a-security.md)).
- A security that several companies' symbols find belongs, session by session, to the companies whose claims on it are least contradicted: a cover page or SEC's ticker file showing a company with the symbol the security traded under that day is a claim, and a cover page naming other symbols only a denial ([ADR-0029](adr/0029-who-holds-a-security.md)).
- While a company holds a security that its cover pages name as its shares, the others that they never do, preferred shares and notes known from SEC's ticker file alone, are none of its classes.
- A security's symbol on each session is the one its trades were reported under, which Alpaca's bars of each symbol by itself, without its symbol mapping, date exactly, because Alpaca's rename records start in 2019 and SEC's ticker file kept former tickers for years.
- A trade belongs to one company: where Alpaca's history of a ticker runs on into its next holder's trades, so that two companies' securities carry the same bars, the company with the latest evidence of holding its security keeps them, and after a joint report the one whose evidence goes on for longer.
- A security that a company's symbols find but that is a fund or exchange-traded or listed notes belongs to no company: notes by the company's cover-page titles, a security still trading also by its name in Alpaca's asset list or its symbol in SEC's fund ticker file, and one that stopped trading by its symbol in an archived capture of the fund ticker file taken while it traded; the issuer of an exchange-traded note still trading has issued every other security of its that no cover page names as shares.
- Subsidiaries are merged into their listed parent, and a registrant that files its reports together with another lists no symbol that SEC's ticker file maps only to the other, so a utility's subsidiary never carries the utility's shares.
- Market capitalization multiplies the latest share count known before the session, at the scale that its trading makes plausible (`disprop.share_counts`), by the price per ordinary share; a depositary share's ratio comes from its cover-page title when stated, else from its program's Form F-6 registrations, and a foreign issuer without a program lists its ordinary shares.
- A Target qualifies for an Event if its price was at least $5 at the close before Day 0 and it traded on Day 0.
- A Target with its own Event inside the window is excluded from Transfer estimation and kept with a flag.
- A Target that delists inside a Drift horizon receives its final return; an acquired firm's last close already sits at the deal's terms, and a performance delisting (a delisting notice without a merger, after a bankruptcy filing within a year or with closes below $1) takes a replacement return on the session after its last one, -30% on NYSE and NYSE American (Shumway 1997) and -55% on Nasdaq (Shumway and Warther 1999), because free prices end with the listing (`final_returns`).
- Results are reported by size tercile, with a robustness run that includes stocks below $5.
- A size tercile is a third of the session's Universe companies by market capitalization, and a company outside the Universe is placed by the same breakpoints, so a tercile is one size range wherever it is used.
- The share of delisted firms that the ticker map recovers is measured and reported, because coverage before mandatory cover-page tagging (2019-2021) is incomplete.

### 3.3 Point-in-time model

- Every fact carries a Valid time and a Knowledge time, and corrections are appended, never overwritten ([ADR-0016](adr/0016-data-storage.md)).
- Every as-of query filters on Knowledge time, which enforces Prediction moments in data.
- SEC's bulk submissions file is rebuilt nightly and has been wrong for days at a time, so it is checked against EDGAR's own record before use: a filing counts only if EDGAR's quarterly full index of disseminated filings lists it for the same filer.
  Two references point at suspect filings: the monthly archive of EDGAR's XBRL feed, which states each XBRL filing's acceptance time to the second, and the last snapshot kept, since what EDGAR records of a filing when it accepts it (form, filing date, acceptance time, period of report and items) does not change.
  Each suspect's index page settles it, because either reference can be wrong itself: a file that a page contradicts is not kept as a snapshot, so every step goes on reading the last one kept, while pages that agree, as when SEC has corrected a filing, keep it.
  Only filings the project uses are checked, and filings the full index lists but the file drops are reported rather than refused, so that a lasting fault SEC never repairs cannot hold back every later snapshot; a faulty file is refused, never repaired, and not kept in the raw store either, since it builds no table.
  A filing without XBRL whose time is wrong when the file first lists it passes, so each corpus filing's index page, fetched with its documents, must also state the acceptance time the filings table holds, or the filing stops there.
  The live system (section 15) takes each new filing's acceptance time from its index page, never from the bulk file.

### 3.4 Identifiers

| Node kind | Identifier |
|---|---|
| Listed firm | SEC CIK; dated tickers from the ticker map; returns from the primary listed class |
| External entity | Normalized name as disclosed |

## 4. Events and outcomes

### 4.1 Event definitions

- Every 8-K containing Item 2.02 is an Earnings Event, and so is every 6-K that releases new results for a completed period, monthly figures such as TSMC's revenue reports included, or new guidance; an 8-K's other items are part of its content.
- Item 2.02 covers any release of a completed period's results, including updates, so a firm can have several Earnings Events in one fiscal period: a preliminary release, the scheduled release, a guidance update or operating figures such as Tesla's quarterly deliveries.
  Each has a Release kind (scheduled release, preliminary release or update), and Novelty discounts what an earlier one already said.
- The Reported figures task decides each disclosure's Release kind from a sentence it quotes (6.2); a kind whose quote is not found is unknown and counts as unscheduled, so its Event gets no Pre-event moment and never starts a Novelty span.
  An Event takes the strongest kind among its disclosures: a scheduled release, then a preliminary release, then an update.
- Such 6-Ks are found by a keyword filter and confirmed by the Research model, validated on the Gold set; re-furnished results, board resolutions approving statements already released, presentations of results already released and notices are not Events, because a 6-K has no item by which the filer marks a results disclosure.
- A Material Event is an 8-K without Item 2.02 that reports bankruptcy or receivership (1.03), a material cybersecurity incident (1.05, required from December 2023), exit or disposal costs (2.05), a material impairment (2.06), non-reliance on previously issued financial statements (4.02), or the departure or appointment of the CEO or CFO (5.02, identified by the Research model and validated on the Gold set).
- Other filings are not Events.

### 4.2 Day 0 and disclosure time

- The disclosure time of an Event is its EDGAR acceptance timestamp in US Eastern time; EDGAR's filing date is not used, because it moves filings accepted after 17:30 to the next business day.
- The first session that could react to a disclosure is the session it lands in before the close (an early close counts), or else the next session.
- An Earnings Event's Day 0, and its whole Announcement window, is the first session that could react after acceptance.
- A Material Event's Day 0 is its Event date, or the next trading day if the Event date is not one, and its Announcement window runs through the first session that could react after acceptance.
- An Earnings Event whose Event date is one to four trading days before acceptance was released before it was filed, so it is timed like a Material Event.
- An earnings 8-K's Event date is the release date it states: the first date within the ten days before acceptance in a paragraph of Item 2.02 that names a release ("On May 3, 2022, the Company issued a press release"), else its press release's dateline.
  Its cover's date of the earliest event reported is used only where the text states neither and the 8-K reports no item besides 2.02, 7.01 and 9.01, because another item's date comes first: of earnings 8-Ks with other items filed one to four sessions after their cover date, about three in four were released on the day they were filed.
  The table of all filers' Event filings, which has no documents, times each earnings 8-K by the cover rule alone, so that 6.3% of them start before acceptance.
- An Event date more than four trading days before acceptance, beyond the Form 8-K deadline, is unreliable (filers sometimes enter the fiscal period's end), so Day 0 falls back to the first session that could react after acceptance.
- The Filing lag counts trading days from the Event date to the acceptance date.
- A foreign private issuer's 6-K is timed like an 8-K, with the date its release's dateline states ("HSINCHU, Taiwan, R.O.C. - March 10, 2022 -") as its Event date: a dateline one to four trading days before acceptance means the release reached the market before the filing, so Day 0 is that date; otherwise Day 0 is the first session that could react after acceptance.
- Each disclosure is timed by these rules, and a Source's disclosures whose Announcement windows overlap form one Event, so no reaction is counted twice: its Day 0 is the earliest, its window runs through the latest end, it is an Earnings Event if any of its disclosures is one, and its content is all of theirs.
  Only disclosures that are Events on their own count, so the 5.02 and 6-K classifications come first, and at each Prediction moment an Event holds only the disclosures accepted by then.

### 4.3 Abnormal returns and windows

- Daily total returns are computed from raw closes and each security's own splits, dividends and spin-offs, because Alpaca's adjusted bars apply dividends by ticker and so leak them between securities that used one ticker at different times.
- A security's history ends where more than ten sessions pass without a trade, because a delisted ticker can carry placeholder bars and then another security's trades.
- A split, stock dividend or exchange of shares changes the share count only on a session within a few of its recorded date whose price confirms it, because Alpaca's records include splits that never happened, misdated ones and spin-offs recorded as reverse splits; an unconfirmed spin-off of that kind leaves the session's return unknown.
- Splits Alpaca never lists come from the company's XBRL facts, where a later filing reports an earlier period's share counts and EPS restated by the split's ratio; the ratio applies on the session between the two filings that it explains at the open, where several facts agree, a share count among them, and no recorded change falls between the filings.
- A return that is likely wrong is left out: a bad print, which the next session undoes or reverses on thin volume, and a price that at least doubles while the shares traded shrink by about as much without a burst of volume, an exchange of shares that no record dates (new shares out of bankruptcy under the old ticker).
- Announcement-window abnormal returns use a market model with SPY as the market.
- Betas are estimated over trading days −250 to −21 relative to Day 0 with at least 120 valid days, using Dimson (1979) betas with one lead and one lag to correct for infrequent trading, and Day 0's estimates apply to every session of an Event's windows.
- Drift abnormal returns use the Fama-French five factors plus momentum, estimated over the same window; the library is published up to two months late, and a Drift past its last day is unknown until then.
- Industry co-movement stays inside the outcome and is handled in the test design ([ADR-0013](adr/0013-two-modeling-tracks.md)).

| Outcome | Window |
|---|---|
| Source reaction | The Announcement window |
| Transfer | The Announcement window; Day 0 to +1 as robustness |
| Drift | Cumulative abnormal return over the 5 and the 20 sessions after the Announcement window closes: Days +1 to +5 and +1 to +20 for a window of Day 0 alone |

### 4.4 Prediction moments

| Prediction moment | Added information | Predicted outcomes | Applies to |
|---|---|---|---|
| Pre-event | Price history, volatility, network, Event calendar, past reactions | Source reaction; Transfer | Scheduled Earnings Events |
| Release | Shock card, surprise measures | Source reaction; Transfer | Events with Filing lag zero |
| Post-reaction | The Source's full reaction; Targets' Day 0 moves | Drift | All Events |

Every input must have a Knowledge time before its Prediction moment ([ADR-0004](adr/0004-nested-prediction-moments.md)).

## 5. Company network (RQ1)

### 5.1 Link attributes

These rules seed the annotation guide.

| Link | Attribute | Values and rule |
|---|---|---|
| Supply | What flows | Goods the Customer uses or builds into its products (including what a contract manufacturer or foundry makes for it), services, IP license, or distribution when the Customer resells the Supplier's products; otherwise unknown |
| Supply | Supplier's Dependency on the Customer | Revenue share when disclosed; otherwise largest customer, significant customer, or mentioned |
| Supply | Customer's Dependency on the Supplier | Sole source, limited sources, one of several, or mentioned |
| Supply | Input specificity | Specific if the text says custom, proprietary, sole or single source, qualified supplier, lengthy qualification, or designed for the Customer; generic if commodity, standard, readily available, or multiple sources; otherwise unknown |
| Competition | Prominence | Named as a principal competitor, or listed among several |
| All | Currency | Only relationships the passage presents as current; ended, planned or hypothetical ones yield no Link record |
| All | Disclosed by | Either firm or both |
| All | Evidence | The supporting filings, each with a Verified quote |

### 5.2 Documents

| Document | Sections | Yields |
|---|---|---|
| 10-K, 20-F, 40-F | Business description including customer, supplier, raw-material and competition subsections; risk factors; MD&A; concentration and segment notes | Supply and Competition links; Dependency; Input specificity; Unnamed dependencies |
| Exhibit 21 | Subsidiary names | Aliases for entity resolution |
| XBRL concentration facts | Structured, with named members where the filer names the customer | An external check of Supply links |

### 5.3 Extraction pipeline

1. Each annual report's text documents are fetched: the report, exhibits that carry report text (a 10-K's Exhibits 13 and 99, a 20-F's Exhibit 15, every exhibit of a 40-F, whose Annual Information Form, MD&A and financial statements are exhibits) and the subsidiary list (10-K Exhibit 21, 20-F Exhibit 8).
2. Reports are split into sections by their item headings, skipping the table of contents; kept are a 10-K's Items 1, 1A, 7 and 8 and a 20-F's Items 3 (with 3.D, risk factors), 4, 5 and 17 or 18, plus the pages after the exhibits item when the MD&A or financial statements item only points there.
   Exhibits that carry report text are kept whole, and a report whose business description item is not found is filtered whole, so a sectioning failure costs compute, not recall.
3. A high-recall lexical filter selects candidate passages (paragraphs, lists with their lead-in, and tables, each with its nearest heading): a passage that names an organization other than the filer and uses a relationship word, or that states a concentration of customers or sources.
   Organization names are SEC company names known at the report's acceptance and their short forms, acronyms of companies listed then, names ending in a legal form, acronyms the report defines, and capitalized words the report never writes in lower case; common filing vocabulary is excluded by term lists derived from the development sample.
   Every passage is stored with the filter's signals, and the filter's recall is measured on the Gold set with a target of at least 95%.
4. The Research model extracts Link records and Unnamed dependencies per passage as structured output, each with a quote.
5. Quotes are string-matched against the passage, and records that fail are dropped; a quote may join fragments with an ellipsis (a list's lead-in and one of its names), and each fragment must then appear in the passage in the order quoted.
6. Counterparties are resolved (5.4).
7. Link records from both firms' filings are aggregated into Links with Dependency per side (5.6).

### 5.4 Entity resolution

- Aliases come from SEC company names with dated former names, their short forms ("Micron" for Micron Technology), acronyms and first words ("Delta" for Delta Air Lines), each annual report's subsidiary list, and tickers.
- A company's first name is known from its first EDGAR filing and each later one from the rename into it, so a company is no candidate for filings made before it filed anything; an acronym, and the first word of a company with an industry code, which leaves out funds, names it only while it is listed, from its first ticker sighting.
- A ticker ends at the first observation that lacks it (a capture of SEC's maintained ticker file, a later cover page or the snapshot), when its end became known, rather than at its last sighting, and a company is listed until its last ticker ends.
- First words serve the Resolver alone, never the passage filter, which would take every "General" for a company; a first word fits several companies, so the Research model chooses among them from the passages.
- A subsidiary is an alias from the first report that lists it until a later report of the same parent omits it, and the filer's own name as of each filing comes from the filing's EDGAR index page.
- Matching normalizes names, generates candidates known by the disclosure's Knowledge time by exact (a company's name valid then), alias and fuzzy (character trigram) lookup, and lets the Research model choose among the candidates or answer "none".
- Each distinct name in a filing is resolved once, from the passages that use it and each candidate's name, industry, listing and size as of the filing, ranked exact, alias and fuzzy, listed and larger first, of which the best 20 are offered.
- A counterparty without a candidate is kept as an External entity under its normalized name.
- Self-links are dropped, and Links are never inherited through mergers.

### 5.5 Unnamed counterparties

- A disclosed reliance on an unnamed counterparty ("Customer A, 17% of revenue") is kept as an Unnamed dependency of the firm with its stated share, and no Link is created ([ADR-0010](adr/0010-unnamed-counterparties.md)).

### 5.6 Aggregation and Validity periods

- A Link's Validity period starts at the Knowledge time of its earliest supporting filing.
- It ends when neither firm's next annual report re-confirms it, or at the last trade of either firm's shares when it delists or merges.
- Evidence not renewed within 15 months expires.
- Only annual reports read for Links count as next reports, so a firm whose reports are not read neither renews a Link nor ends it, and evidence after a firm has delisted is ignored.
- When both firms disclose the same relationship, the Link keeps both sides' Dependency.
- Each report's evidence keeps the strongest statement of each attribute among its passages, and a Link's attributes at a moment come from each side's latest evidence before it within the current Validity period; the flow is the latest one stated.
- The Links at a moment are computed from the evidence, the reports read for Links and the delistings known then.
- A company is delisted when its shares have not traded for five sessions and a delisting notice (Form 25) was filed from thirty days before the last one on, or without a notice when they have not for sixty, until they trade again; for a company whose trades the store does not hold, a notice and a deregistration (Form 15) within four months stand for it. A notice alone covers one class, and some 210 listed companies withdrew notes, warrants or a second listing and trade on ([ADR-0029](adr/0029-who-holds-a-security.md)).

### 5.7 Baseline networks

| Baseline | Construction, as of each date |
|---|---|
| Industry | Same SIC three-digit code as of each date, from each filer's latest XBRL filing (Financial Statement Data Sets); four-digit as robustness; read from the Universe's code per session, so it needs no table of its own |
| Product similarity | Replication of Hoberg and Phillips TNIC: cosine similarity of the product vocabulary (nouns by WordNet, words it does not know, and proper nouns; places and words in more than a quarter of the descriptions left out) of 10-K business descriptions, as of each month's end from each Universe firm's latest 10-K within 15 months, so lagged to filing dates; peers above the threshold that matches the share of SIC three-digit pairs then; pairs linked vertically by input-output tables are kept, since that baseline is deferred |
| Return correlation | Each firm's top 10 and top 20 partners by trailing 252-day return correlation as of Day −21 |

## 6. Shock cards (RQ2)

### 6.1 Inputs and Masking

- The Event's disclosures: each 8-K's body and all its exhibits, or each 6-K.
- For Novelty, the Source's earlier Shock statements, from its Events since and including its previous scheduled release, of disclosures accepted before the Event.
- For the guidance change, the Source's latest earlier guidance for each item and horizon, from its earlier Reported figures.
- The Source's name, ticker and brand names are masked in all inputs, and counterparty names stay visible.
- Names and tickers come from the dated aliases (5.4): every name, short form, acronym and ticker of the Source known at the disclosure, current or given up, since a former name ("formerly AmerisourceBergen") names it as surely, and its subsidiaries listed then; brand and product-line names come from a Research model task that lists them from the opening of the business description of each of the Source's annual reports, each name quoted and verified, and used from that report's Knowledge time.
- They become the placeholders [Company], [Ticker] and [Brand n], numbered per Source in order of first listing; a name counts only where it is capitalized, web and e-mail addresses and every symbol after an exchange's name are masked too, and so is the first word of a multi-word name unless the text also uses it as an ordinary lower-case word ("Ford" for Ford Motor, not "General" for General Motors).

### 6.2 Pipeline

1. Parse the disclosure into narrative and tables.
2. The Research model extracts Reported figures from the disclosure's tables and text: GAAP diluted EPS and adjusted EPS, labeled apart, revenue, and guidance per item and horizon, each with its period and a quote (the table row or sentence) that must appear in the disclosure and contain the value.
   It reads a masked excerpt of at most 24,000 characters: the opening of each document, paragraphs that guide, the tables whose rows report earnings per share, revenue or an outlook, and other text that states them, as in releases without table markup.
   The same call decides the disclosure's Release kind, quoting the sentence it rests on, such as the headline.
   The figures' accuracy is measured automatically against the XBRL facts filed later for the same period: a quarter against the 10-Q, and a fourth quarter through the release's full-year figures against the 10-K, because few filers tag a three-month fourth quarter; foreign private issuers tag only the full year.
3. The Research model splits each window of the masked narrative into Shock statements and types them in the same call, each with its Verified quote ahead of its fields (6.3), as Link extraction does; long disclosures span several windows.
4. A second, short call per Event and Channel judges Novelty by comparing the Event's statements with the Source's earlier verified statements of that Channel, from its Events since and including its previous scheduled release and at most 400 days back, of disclosures accepted before the Event; a Channel without earlier statements is new without a call.
   Whether an earlier Event was a scheduled release is judged from its disclosures accepted before the Event, too.
   A statement judged changed or reiterated must name the earlier statement it matches, and one that names none counts as new, since nothing shows an earlier statement on its subject.
   An Event's Release kind is the strongest verified kind among its disclosures.
5. Resolve counterparties (5.4), each name once per disclosure from the masked quotes that use it; the Source is never a candidate.
6. Assemble each Event's Shock card: its verified statements with their Novelty and resolved counterparties, its Reported figures and guidance, and its Release kind.
7. Read each verified quote back as filed, for display: the statement's window is masked again keeping each character's place in the original, and the quote's fragments are mapped back; research steps read only the masked quotes.

### 6.3 Shock statement fields

| Field | Values | Rule |
|---|---|---|
| Channel | One of eleven (below) | The economic quantity the statement is about |
| Subject | A few words, as "[Brand 1] demand" | What the statement concerns, so that statements of different disclosures about the same thing can be matched for Novelty |
| Quantity direction | Up, down, or not applicable | Movement of the Channel's quantity, independent of whether it is good for the Source |
| Tone | Positive or negative for the Source | How the statement bears on the Source's value |
| Scope | Firm-specific, market-wide, economy-wide | Market-wide only if the statement attributes the cause to the industry, the end market, customers' markets or a named input market; economy-wide only if it attributes it to macro conditions; otherwise firm-specific |
| Timing | Realized or forward-looking | Forward-looking if it concerns future periods, including guidance |
| Novelty | New, changed, reiterated | Against the Source's earlier statements since and including its previous scheduled release: new if none is on the same Channel and subject; changed if the latest such statement differs in direction, magnitude or value; otherwise reiterated |
| Magnitude | Minor, moderate, major, plus stated numbers | Major if a stated change is at least 10% or a guidance midpoint moves at least 5%, or the statement calls it significant or material; moderate if a stated change is 3-10%; otherwise minor |
| Counterparties | Firms with roles | Resolved through 5.4 |
| Evidence | Verified quote | Required |

Quantity direction and tone are separate fields because the Sign matrix depends on how the quantity moves, while a capex cut, for example, can be good or bad for the Source.

| Channel | Quantity | "Up" means |
|---|---|---|
| Demand | Demand for the Source's products, including orders, bookings and backlog | More demand |
| Supply | The Source's ability to produce or deliver | More capacity or availability |
| Input cost | The cost of the Source's inputs | Higher costs |
| Pricing | The Source's selling prices | Higher prices |
| Inventory | The Source's own inventory | Inventory build |
| Investment | The Source's capital and R&D spending | More spending |
| Financial condition | The Source's financial health | Healthier |
| Corporate control | Changes in ownership or perimeter | Not applicable; subtype is acquired, acquirer, divestiture or spin-off |
| Reporting integrity | Reliability of the Source's reporting | Not applicable; statements are restatements or irregularities |
| Regulation | Regulatory burden on the Source | More restrictive or costly |
| Idiosyncratic | Management, one-off legal items, firm-specific incidents | Not applicable |

Destocking by the Source's customers is typed as Demand down from the Source's perspective, not as Inventory.

### 6.4 Surprise measures

- SUE is the change in GAAP diluted EPS, the measure XBRL tags, from the same quarter a year earlier, divided by the standard deviation of that change over the prior eight quarters, requiring at least six of them (Bernard and Thomas 1990; Livnat and Mendenhall 2006).
- Revenue surprise uses the same construction on revenue (Jegadeesh and Livnat 2006).
- The current quarter's EPS and revenue come from the disclosure's Reported figures, and each earlier quarter, as known before the disclosure, from the latest XBRL fact filed for it, else from the Reported figures of its own release (the fourth quarters most filers never tag, and every quarter of a foreign private issuer, which tags only its years), else for a fourth quarter from its year's fact less the year's first nine months.
- Earlier EPS is restated for the splits and stock dividends of the Source's traded class since it was reported, as a later filing would restate it.
- Revenue's history comes from the XBRL concept whose value matched the Source's own release of an earlier quarter, else from the concept that reports most of the history's quarters, and is bridged by any other concept that agrees with it to 0.1% wherever both report a quarter.
- Guidance change is the new guidance midpoint minus the prior midpoint, divided by the absolute prior midpoint, per item and horizon, with flags for initiated and withdrawn guidance (Hand, Laurion, Lawrence and Martin 2022).
  A horizon is matched by the guided period's place in the fiscal year (a quarter, a half or the full year) and its fiscal year, which the Reported figures task reads with each guidance item, because releases often omit the year ("fourth quarter", "full-year"); guidance whose latest earlier guidance was withdrawn counts as initiated.

### 6.5 Event-level features

- For each Channel, Scope and timing combination, the net signed intensity is the sum over its statements of the quantity-direction sign times a magnitude weight times a Novelty weight.
- The Explanatory track uses fixed weights set before the freeze (section 21).
- The Predictive track receives the raw components and learns their weights within each training window: for every combination, the statements saying up less those saying down, apart by magnitude and by whether they are novel (new or changed) or reiterated.
  Corporate control, by subtype, Reporting integrity and Idiosyncratic have no quantity direction, so they count their statements instead.
- Statement counts per combination, net Tone per Channel and direct counterparty mentions per counterparty are also features.
- The product's readable Shock card is rendered from the typed statements and their quotes, never from free-text summaries.

### 6.6 Event classification

- 6-K filings that pass the keyword filter are classified by the Research model as releases of new results or guidance or not, validated on the Gold set.
- Item 5.02 filings are classified by the Research model as a CEO or CFO change or not, validated on the Gold set.
- Each decision quotes the sentence it rests on, and a positive decision counts only when its quote is found in the text the model read: the start of each document, an 8-K's from its first item.

## 7. Sign matrix

The Sign matrix gives the predicted sign of Transfer for a Source shock in the stated direction; the opposite direction flips every sign.
"0" predicts no effect and is tested for equivalence; "?" makes no prediction and is tested two-sided as exploratory.
Economy-wide statements carry no Link-specific prediction, because the market model removes market-wide movement.

| Channel and Quantity direction | Scope | Supplier | Customer | Competitor | Basis |
|---|---|---|---|---|---|
| Demand down | Firm-specific | − | 0 | + | Cohen and Frazzini 2008; Lang and Stulz 1992 |
| Demand down | Market-wide | − | − | − | Contagion |
| Supply down | Firm-specific | − | −, stronger with Input specificity | + | Barrot and Sauvagnat 2016 |
| Supply down | Market-wide | ? | − | + | Shortage pricing |
| Input cost up | Firm-specific | ? | ? | + | Source disadvantaged |
| Input cost up | Market-wide | ? | ? | − | Shared input prices |
| Pricing down | Firm-specific | ? | + | − | Cheaper inputs; price pressure |
| Pricing down | Market-wide | ? | + | − | Market prices |
| Inventory down | Firm-specific | − | 0 | ? | Bullwhip |
| Inventory down | Market-wide | − | ? | − | Bullwhip |
| Investment down | Any | − | 0 | ? | Capital-goods suppliers |
| Financial condition down | Firm-specific | − | − | ? | Hertzel et al. 2008; Lang and Stulz 1992 |
| Financial condition down | Market-wide | − | − | − | Contagion |
| Corporate control: Source acquired | n/a | − | 0 | + | Fee and Thomas 2004; Song and Walkling 2000 |
| Corporate control: Source acquires a Competitor | n/a | − | ? | + | Fee and Thomas 2004; Eckbo 1983 |
| Reporting integrity | n/a | ? | ? | − | Gleason, Jenkins and Johnson 2008 |
| Regulation up | Firm-specific | 0 | ? | + | Competitive effect |
| Regulation up | Market-wide | ? | ? | − | Shared burden |
| Idiosyncratic | Any | 0 | 0 | 0 | Negative control |

### 7.1 Equivalence tests

- Cells predicting "0" are tested with two one-sided tests.
- The margin is one tenth of the mean absolute estimate across the predicted-nonzero cells of the same role, a rule fixed before the freeze.

## 8. Research models

- The main Research model is chosen by a pre-registered comparison on the Gold set development split among open-weights models with documented cutoffs no later than August 2024 that run on the available GPU: gpt-oss-20b (cutoff June 2024) is expected, gpt-oss-120b joins if an 80 GB GPU is available, and Gemma 3 (cutoff August 2024) is the candidate from another family ([ADR-0011](adr/0011-research-models.md)).
- No second-pass verifier runs; quote verification and the Gold set measure accuracy.
- Every model whose outputs feed features or results, including the FinBERT sentiment baseline, has a cutoff documented or bounded by its release date no later than August 2024.
- The Final holdout therefore starts in November 2024.
- The Gold set pre-fill comes from Qwen3, which can never be a Research model because its cutoff is undocumented.
  It is served like the Research models, on a server set apart in the settings (`DISPROP_PREFILL_*`), and runs their tasks on the unmasked text the author labels, so its quotes can be found there.
- Fine-tuning with LoRA is allowed only on human-decided Gold set development labels.
- Models are served behind an OpenAI-compatible server (vLLM on the in-house GPU machine, without its batch-invariant mode; never on the Mac, which cannot hold them), and the content-addressed output cache is the record: a call's first answer counts, and a rerun of the models does not repeat it exactly ([ADR-0017](adr/0017-pipeline-and-reproducibility.md)).

## 9. Gold set and RQ1 validation

### 9.1 Gold set

| Component | Unit | Size |
|---|---|---|
| Annual reports | Every relationship in each passage the filter selects, pooled from both models and the author's review, and in 1,000 of the passages it rejects | 50 reports |
| Link precision audit | Extracted Link records | 300 |
| Shock cards | Disclosures that are Events on their own, labeled per Channel with Quantity direction, Scope, timing and Novelty, and with their Release kind | 100 |
| Statement audit | Extracted Shock statements | 300 |
| 6-K classification | 6-K filings, release of new results or guidance or not: 150 passing the keyword screen and 50 failing it | 200 |
| CEO and CFO changes | Item 5.02 filings: 75 passing the keyword screen and 25 failing it | 100 |

- Sampling is stratified by era (2015-2019, 2020-2022, 2023 to the Final holdout, and the holdout from November 2024) with equal allocation, by filer type, and by Fama-French 12 sector and size tercile at filing, and the audit samples also by Link type; every item keeps its chance of being drawn, so estimates are weighted back to the corpus ([ADR-0012](adr/0012-gold-set.md)).
- The split is 30% development for prompts and fine-tuning and 70% frozen test, by firm, so no firm has items in both.
- Every item comes from firms outside the development sample (section 14), because sectioning, the passage filter and the prompts are developed on its filings.
- Rejected passages are sampled by the filter signal they lack, and the 6-K and 5.02 filings come from pools whose screens are read first, so the filter's and the screens' recall are measured.
- Shock card disclosures are drawn as ordered reserves by kind (60% 8-K Earnings Events, 20% 6-K releases, 20% Material Events) and labeled in order until each stratum has its quota of Events, since a 6-K or a 5.02 filing is an Event only once classified.
- The author decides every label in a local labeling tool (`disprop gold label`), starting from the Qwen3 pre-fill, and labels a random 20% blind; the audits show the evidence but not the Research model's fields.
- The rules for every field are in the [annotation guide](annotation-guide.md), which the tool shows next to each field.
- The drawn sample and the labels are kept in git under `gold/` ([ADR-0023](adr/0023-gold-set-in-git.md)).
- Reported figures are checked automatically against XBRL facts.
- Blind-versus-pre-filled agreement and test-retest stability under a reworded prompt, beyond what a second reading in the same words changes (`disprop model stability`), serve as ambiguity signals, and ambiguous fields are coarsened before the full corpus runs; no outcome is read for it ([ADR-0028](adr/0028-explanatory-specification-and-live-forecasts.md)).
- Events of the development split, whose labels shape the prompts, are excluded from H2b.

### 9.2 Evaluation layers

| Layer | Measures |
|---|---|
| Intrinsic accuracy | Precision, recall and F1 of Link records and Links by type, direction and counterparty; Dependency and entity accuracy; filter and screen recall; weighted to the corpus by each item's chance of being drawn, per stratum, with intervals from a bootstrap over firms (`disprop gold evaluate`) |
| External agreement | Supply links against customers named in XBRL concentration facts; Competition links against product similarity (`disprop hypotheses network`) |
| Unique coverage | Share of Links absent from each baseline network; overlap statistics |
| Fundamental co-movement (H1) | Supplier sales growth regressed on Customer sales growth in the same quarter, with industry-by-quarter fixed effects, against Control pairs, with a Dependency interaction |

## 10. Explanatory track

- The unit is a Source Event and a measured firm, a Target with its roles or a control firm, once each ([ADR-0028](adr/0028-explanatory-specification-and-live-forecasts.md)).
- Each linked pair gets up to three Control pairs: firms in the Target's SIC three-digit industry on Day 0, with no Link to the Source, passing the Target filters, without their own Event in the window, nearest in log market capitalization within the tolerance in section 21.
- The outcome is Transfer or Drift.
- Regressors are the signed intensities of the Sign matrix's rows, alone and by Target role; Dependency and, for Supply shocks reaching Customers, Input specificity moderate the shocks summed with their predicted signs.
- Controls are the Source's own reaction interacted with role, baseline-connection indicators, and Target size, beta and liquidity.
- Industry-by-Day-0 fixed effects absorb industry-wide movement, so effects are identified against Control pairs.
- Standard errors are clustered by Day 0 date and by Target (Petersen 2009).
- Sign matrix cells are tested one-sided where predicted, with false-discovery-rate control; "?" cells are two-sided and exploratory; "0" cells use equivalence tests; headline claims require t > 3 (Harvey, Liu and Zhu 2016).
- The nested content test compares the model with the Source's own reaction alone against the model adding content: for Transfer by joint Wald tests on the content terms, and for Drift at Post-reaction also by walk-forward out-of-sample gain.
- Placebos are Rewired placebos, Control pairs and Pseudo-Events.
- Lookahead tests compare effects before the Training cutoff with the Final holdout and include the re-identification rate under Masking as a covariate.
- A robustness run removes Targets and control firms with news of their own in the Announcement window: an 8-K or 6-K of any item that the market could first react to inside it, for every Event; and a headline about them published from the close before the window through its close, for windows from 29 April 2026, when the headlines start ([ADR-0026](adr/0026-headlines-and-own-news.md)).

## 11. Predictive track

This section is the Applied Machine Learning course component.

### 11.1 Targets

Quantiles at 5, 10, 25, 50, 75, 90 and 95% of the outcome predicted at each Prediction moment (4.4).

### 11.2 Features

| Group | Features |
|---|---|
| Target | Size, beta, 60-day volatility, total and idiosyncratic, Typical move, liquidity, sector, past own reaction magnitudes, past Transfer from the same Source, Link count, Unnamed dependency share |
| Source | The Target's measures from size to past own reaction magnitudes, Event class and type, Filing lag, preliminary flag, disclosure time of day |
| Content (Release onward) | Shock card features, surprise measures |
| Prices (Post-reaction) | The Source's full reaction and the Target's Day 0 move |
| Link | Type, role, Dependency on both sides, Input specificity, disclosed by, evidence count, Link age, direct mention in the Event, baseline-connection indicators |
| Regime and calendar | VIX, 20-day market realized volatility, Events per week, calendar effects |

- Company and regime features are tables by session, each row with the Knowledge time of its last input: a company's when after-hours trading ends, four hours after the close, because a daily bar's volume counts those trades, and the regime's 15 minutes after the close, when VIX closes.
- An Event's features describe it as its first disclosure showed it (4.2), with the Source's and the market's state from the latest rows known strictly before the earlier of that disclosure's acceptance and the open of its Day 0, so they serve every Prediction moment; the disclosure's class, kinds, Filing lag and time of day are known from the Release moment.
- Size is the log market capitalization with the size tercile, and beta the Dimson beta of the abnormal returns (4.3); volatility, idiosyncratic volatility, Amihud (2002) illiquidity and dollar volume run over 60 sessions of one-session returns and need 40 of them.
- The Typical move is the mean absolute abnormal return over one-session returns, a return's weight halving with every 20 that follow it, and needs 40 of them; it is the unit the models forecast in (11.3).
- Idiosyncratic volatility and the Typical move use the market model's abnormal returns, not the Fama-French factors', because the factors are revised after the fact (3.1).
- Sector is the Fama-French 12 industry of the SIC code known then, unknown where the code is learnt only from a later filing.
- Events per week counts the Universe's Events with Day 0 in the five sessions through the row's, as known by its Knowledge time; it reads 8-K items alone, so 6-K releases and officer changes, which need classification, are left out.
- Calendar effects are Day 0's weekday, month and whether a market holiday follows it.
- Content is a table per Event and moment that knows it: at the Release moment from the disclosures accepted by the first acceptance, at Post-reaction from all of them; a surprise measure is the first known disclosure's that has one, and an item's guidance change the mean over its horizons.
- A pair's Target state follows the Source's rule, the latest rows known strictly before the cutoff, and its Link features come from the evidence filed by the Event's first acceptance, at which the Targets are decided; evidence count and Link age run from the first report that stated the Link, the Link count is of open Links with other Listed firms, and the Unnamed dependency share is the largest share of revenue that the Target's latest report attributes to one unnamed customer.
- Baseline-connection indicators are the same SIC three-digit code, the pair's trailing return correlation as of Day −21 with whether the Target is among the Source's top 20 by it, and whether the two were product-similarity peers in the latest month closed.
- Past reaction magnitudes and past Transfer are means over the last eight earlier Events whose Announcement window closed before the cutoff.
  They and the Post-reaction prices are outcomes, so they join only after the Pre-registration tag; the content and pair tables hold none and wait only for the Research model's outputs.

### 11.3 Models

- Baselines are a zero-mean distribution scaled by the firm's Typical move (the volatility baseline), the Source reaction times return correlation for Drift, and the average Transfer to the Target's industry for Transfer.
- The main model is gradient-boosted quantile regression (LightGBM, pinball loss), which forecasts in units of the firm's Typical move before the Event, so it starts from the volatility baseline.
- The linear quantile twin uses the same features with only the theory's interactions and is preferred if it matches the main model.
- Baseline networks and content representations (none, FinBERT sentiment, the taxonomy) are swappable inputs to the main model, compared on the same rows ([ADR-0028](adr/0028-explanatory-specification-and-live-forecasts.md)).
- Feature representations are swappable too ([ADR-0027](adr/0027-autoencoder-comparison.md)): the main model reads the features themselves, the Latent values into which an autoencoder compresses them, or as many principal components.
  The autoencoder is pretrained in each fold on the rows its model is fitted on, without outcomes, then frozen, and used for nothing but the compression; whether the main model forecasts better with it or without it is H4d.
- Hyperparameters are tuned on the last training year of each fold with a fixed search budget, equal for every representation, and crossing quantiles are rearranged (Chernozhukov, Fernández-Val and Galichon 2010).
- The product uses the model with the lowest walk-forward pinball loss among those that read the features themselves, whose attributions name them, confirmed once on the Final holdout.
- Every forecast carries TreeSHAP attributions for the tree models.

## 12. Calibration and portfolio impact

- Quantiles are calibrated with conformalized quantile regression on the most recent 12 months of resolved forecasts within each fold's training period, in the units they are forecast in, the firm's Typical move, so a volatile firm's range widens by more than a calm one's ([ADR-0014](adr/0014-calibrated-risk.md)).
- Calibration is separate per Calibration group: VIX tercile, by the breakpoints of the sessions the model was fitted on, Event class, size tercile and Target role.
- Adaptive conformal inference updates the miscoverage level online through each walk-forward year in its dynamically tuned form (Gibbs and Candès 2024), which weights a grid of step sizes by their recent loss, so no step size is fixed in advance (section 21).
- The product shows the Expected impact with 80% Impact ranges and 95% stress ranges.
- Research reports coverage at 50, 80, 90 and 95% per group, interval width, the interval score and pinball loss.
- Baseline ranges for each holding and the portfolio over the next 1 and 5 trading days come from an exponentially weighted volatility model, conformally calibrated on days without Events: the multiplier of the horizon's volatility is the conformal quantile of standardized absolute returns resolved in the 12 months before each month, per size tercile.
- Portfolio Impact ranges resample whole past Day 0 dates of the same regime: each holding takes the standardized error of a different firm of that date, a Source's or a Target's as the holding is, so same-day correlation is kept without a model of it.
- The Network event calendar adds the forecasts made so far of the coming five trading days' releases to the Baseline range in the same way; a release still to come is forecast the evening before it.
- Portfolio coverage is evaluated on random, sector-concentrated and index-like synthetic portfolios.
- Every forecast shows the Track record of its Calibration group.

## 13. Evaluation protocol

- Walk-forward evaluation predicts each year from 2020 with expanding training windows of at least three years and a 20-trading-day embargo.
- The Final holdout covers Events from November 2024 through October 2026 and is opened exactly once with frozen models, by the git tag `final-holdout`; until then the walk-forward leaves its Events out ([ADR-0015](adr/0015-preregistration.md)).
- Forecast comparisons use Diebold-Mariano tests and the Model Confidence Set (Hansen, Lunde and Nason 2011).
- Coverage and the independence of misses are tested per Calibration group, after Kupiec (1995) and Christoffersen (1998).
- Forecasts made for one session share its news, so every test takes a session, not a forecast, as its unit: losses are averaged within each session first (Gu, Kelly and Xiu 2020), and misses are summed by it.
- The hypotheses are in [docs/preregistration.md](preregistration.md), frozen by a tagged commit after the network and Shock cards are built and intrinsically validated, and before any outcome is joined to Events ([ADR-0015](adr/0015-preregistration.md)).
- Every pre-registered hypothesis is reported, and anything added after the freeze is labeled post hoc.
- Live forecasts in the Prospective forecast log are evaluated for coverage as a prospective test.

## 14. Data engineering

- Raw files are immutable and content-addressed, documents kept compressed under the address of their content; derived tables are Parquet datasets computed with DuckDB and Polars; the API reads a DuckDB file published from the results ([ADR-0016](adr/0016-data-storage.md)).
- Pipeline steps are plain Python functions in one registry, partitioned per filing for extraction, per corpus for Events and their features, per year for company features, and per outcome, test year and forecaster for the walk-forward evaluation; a small runner recomputes only stale partitions, and the live pipeline calls the same steps ([ADR-0017](adr/0017-pipeline-and-reproducibility.md)).
- A partition's fingerprint covers what it reads as known at its Knowledge time: its own filing's row, its Source's rows known by then, or a whole table as known then, with ends learnt later read as open, so a new snapshot leaves earlier partitions current unless something known before them changed.
- While a step computes, it can read nothing that its partition's fingerprint does not cover, so an incremental build equals a fresh one; a whole table declared as known at a moment is the one exception, which a lookup built once, such as the Resolver, reads whole and filters to that moment itself.
- Checks cover schema, value ranges, coverage (price sanity, ticker-map coverage, Link record fields) and leakage, and failures block downstream steps.
- Leakage tests assert that no feature row has a Knowledge time later than its Prediction moment.
- Every result carries a Run manifest.
- Language-model calls go through one client to any OpenAI-compatible server and are cached by model hash, runtime, prompt version and input hash.
- A model step computes its stale partitions at once and sends every partition's calls through one pool as large as the server's limit on concurrent sequences, so the server's batch stays full whether a partition makes one call or dozens.
- HTTP clients respect each provider's rate limits, including SEC fair access with a declared User-Agent; every process on the machine shares them, so that the live loops and a backfill stay within them together.
- Development uses a sampled dataset with the same code and configuration: 48 firms in six supply chains with Events of 2021-2023, listed in `src/disprop/development_sample.py`.
- Document steps are partitioned per filing, and the setting `DISPROP_CORPUS` (`development`, `gold` or `full`) decides which filings they cover, so the full corpus reuses the other two corpora's partitions; the gold corpus holds the Gold set's drawn filings (9.1).

### 14.1 Extension points

The architecture keeps every deferred item addable without restructuring:

- **Links**: one table of typed Links between typed nodes, so new Link types and node kinds are new values.
- **Events**: Event classes are configuration over forms and items, so new kinds are configuration plus, where needed, a classification task.
- **Outcomes**: keyed by Event, firm and window kind, and Prediction moments are an ordered enumeration, so intraday windows and Early reaction are new values.
- **Data providers**: interfaces for prices, headlines, option quotes and calendars, so paid or display-licensed feeds replace free ones without touching research code.
- **Language-model tasks**: each is a versioned prompt, an output schema and a validator, so a verifier, an identification step or a new extraction is a new task.
- **Pipeline**: new analyses are new steps over existing tables, and the steps can become Dagster assets.
- **Predictive models**: one registry of forecasters, each a Feature representation and a model behind common interfaces, with its tuning trials.
- **API and clients**: a versioned API and a shared TypeScript package, ready for a web app.

## 15. Live system

- New filings are detected by polling EDGAR's Latest Filings feed every 30 seconds within SEC fair-access limits ([ADR-0019](adr/0019-live-pipeline.md)).
  Each one's acceptance time, its Knowledge time, comes from its index page, never from SEC's nightly bulk submissions file, which has given wrong times and phantom filings (3.3).
- The live filings carry on from the last bulk file kept, one partition per filing date: the feed says which 8-Ks and 6-Ks to read while a date is open, each read as soon as EDGAR posts its index page and kept with when the feed first listed it, and EDGAR's daily index, published the same evening, lists every filing of the date and closes it ([ADR-0025](adr/0025-live-filings-and-silent-push.md)).
- After each publish that adds a filing, the live loop sends the user's devices a silent push if they have updates no push has announced, at least 20 minutes apart; the push wakes the app, which checks the updates feed and decides how to deliver them (16.2).
- The same pipeline steps process them, with the Research models on the in-house GPU machine; filings accepted while it is unavailable wait until it returns.
- Release-moment outputs target 15 minutes from acceptance at the 95th percentile.
- End-of-day prices come from Alpaca nightly between 01:00 Eastern, when the last session's bars are final, and 06:00, when EDGAR opens, starting by 05:00 and fetching only the sessions after each security's latest bar, and the bars traded under each symbol itself since the last night, which date ticker changes; intraday prices shown in the app are delayed by 15 minutes.
- Upcoming earnings dates and consensus come nightly from the Alpha Vantage and Finnhub free tiers where a key is set, with a history-based fallback labeled as estimated, and Implied moves of the coming week's releases from Alpaca's indicative option quotes.
- New annual reports update Links in a nightly batch, which also refreshes Baseline ranges; headlines are fetched every half hour, as fiscal.ai publishes them in batches at about :01 and :31 past the hour.
- Deployed models stay frozen with online recalibration; retraining creates a logged model version shown in the app.
- A second loop types new Events and forecasts them, and each morning the releases a calendar feed dates to the day (`disprop live forecast`), and every live forecast is written to the Prospective forecast log before its outcome exists, with a daily hash committed to git ([ADR-0028](adr/0028-explanatory-specification-and-live-forecasts.md)).
- Monitoring covers pipeline failures, filings missing against the EDGAR daily index, coverage drift per Calibration group and latency; each live filing records when the system first read it and whether the feed listed it or only the daily index did, and the feed's listings when it first did, and the API's status reports the loop's latest poll, push and failure, and why the latest push reached no device if it did.

## 16. Product

### 16.1 Mobile screens

This section and 16.3 are the Smart Mobile Applications course component.

Every screen leads with a sentence that answers its question, and shows what supports it below.

| Screen | Contents |
|---|---|
| Today | The portfolio's 1-day and 5-day ranges and its value over past closes; the holdings and the watchlist, each with its range and next relevant Event with its date (marked estimated when applicable); the latest Events at the user's companies |
| This week | Network event calendar with the portfolio's weekly Impact range, top contributors and Implied moves |
| Event | What the disclosure may do to the user's holdings, the Shock card with quotes, Reported figures next to consensus, the Source's forecast against its actual reaction, a "spreads to" list with Impact ranges and Link evidence, the one-hop graph, the forecast timeline across Prediction moments, headlines |
| Company | Its range, next release with consensus and Implied move, Links by role with evidence and filing links, Unnamed dependencies, recent own and linked Events, Hidden exposure sources, Track record, headlines |
| Exposure | Hidden exposure by Source, Channel, and favorable or unfavorable |
| Record | The Track record: coverage per Calibration group over time and the Prospective forecast log |
| Updates | Each update with its Delivery mode, its Urgency and why it came the way it did |
| Settings | Holdings, delivery preferences, the connection, Replay, model version, data notes |

### 16.2 Context-aware delivery

This section is the Ambient Intelligence course component.

- The app senses the user's context on the device: motion activity, semantic place learned from its own location samples, calendar availability, charging, app use in place of screen state, which iOS does not expose, and time of day with quiet hours ([ADR-0024](adr/0024-delivery-on-the-device.md)).
- Each update gets an Urgency from the thesis outputs, computed by the API; until the Predictive track is frozen it is a Baseline Urgency: the share of the portfolio's 1-day Baseline range that the update's company can move; once an update's Event is forecast, it is the change the Event makes to the portfolio's Expected impact, or a quarter of the width it adds if that is more, over the half-width of the portfolio's 1-day range; both are halved for every 12 hours until the next session opens.
- Interruptibility comes from rules on the sensed context, and a delivery policy weighs Urgency against it and chooses a Delivery mode: notify now, add to the next Digest, or update only the home-screen widget, which shows the portfolio's state at a glance.
- The policy starts from rules and adapts to the user's responses with a contextual bandit (linear Thompson sampling); an update of Urgency 0.5 or more always notifies, with a Time Sensitive notification that passes through Focus, and raw context and learning stay on the device.
- The app decides when the live pipeline's silent push wakes it, when the user opens it, or when the system runs its background check, and each decision logs which, since decision moments that follow the user's own phone use would sample the very context the policy learns about ([ADR-0025](adr/0025-live-filings-and-silent-push.md)).
- Every decision is logged with its context, the probability of each mode, and the user's responses; a decision earns 1 when its update is opened within two hours of delivery and -0.5 for a notification dismissed or put off; Android reports no dismissals, so there only "Not now" puts one off ([ADR-0024](adr/0024-delivery-on-the-device.md)).
- It is evaluated in a single-user field study during an earnings season, comparing policies offline on the logged decisions and responses by inverse propensity scoring, its self-normalized form and doubly robust estimates.

### 16.3 Behavior

- Holdings are entered manually as tickers and share counts.
- Updates arise from a Release at a held or watched stock, a Release at an unheld linked Source whose impact on the portfolio crosses a threshold, and the daily post-close Drift outlook, and all of them go through the delivery policy; until the Predictive track is frozen, every Release at a Source linked to a holding is an update, and its Baseline Urgency decides how it is delivered.
- Product language uses Expected impact, Impact range, upside, downside and exposure, never buy, sell or price target, and Drift is always shown next to its Impact range ([ADR-0018](adr/0018-personal-deployment.md)).
- Until the Predictive track is frozen, the app shows Baseline ranges in place of Impact ranges, so no Event outcome is analyzed before the Pre-registration freeze.
- The stack is FastAPI with a generated TypeScript client and one Expo app for iOS and Android ([ADR-0020](adr/0020-application-stack.md)).

## 17. Deployment

- The pipeline, the serving database and the API run as systemd user services on the in-house GPU machine ([deploy](../deploy/README.md)), and the author's Mac serves only development ([ADR-0021](adr/0021-deployment.md)).
- The forecast log, the app's state, the models' outputs, the raw data and the tables are backed up nightly to storage the author controls (`disprop backup`).
- The API is reachable only over a Tailscale private network with a device token.
- Pushes are silent and carry only when they were sent; the notifications the app shows carry only the Event and its Expected impact.
- The app is installed as local builds on iOS and Android; iOS builds are signed by the paid Apple Developer Program, which remote push and Time Sensitive notifications need, and a development build without both can be signed by a free Personal Team ([ADR-0025](adr/0025-live-filings-and-silent-push.md)).
- The repository is public on GitHub under the MIT license, without data, and CI runs on GitHub Actions.
- `main` cannot be force-pushed or deleted, and a pull request merges into it with a merge commit once CI passes.

## 18. Build order

Phases are ordered by dependency; the courses' deadlines add no constraint.
Work that depends on no earlier phase runs in parallel with it: the app on its own branch, and the Ambient Intelligence component and the forecasting feature tables while the full-corpus model runs hold the GPU.

1. Repository scaffolding: the Python workspace, tooling, the step runner, checks and the leakage-test harness.
2. Point-in-time foundation: EDGAR and XBRL ingestion, the ticker map, Alpaca prices, entity master, Universe, Events with Day 0, daily abnormal returns, the development sample.
3. Network and Shock card pipelines on the development sample: sectioning, passage filter, extraction, entity resolution, Links, baseline networks, Reported figures, Shock statements and typing.
4. The TypeScript workspace, API and mobile app on the network, Events, Shock cards and Baseline ranges, with live polling and notifications (Smart Mobile Applications), built alongside phases 3 to 6 on the tables that exist, the model steps' tables filling in as their GPU runs land.
5. Gold set tooling and labels; Research model comparison.
6. Full-corpus network and Shock cards; surprise measures; intrinsic RQ1 and RQ2 evaluation.
7. Pre-registration completed and frozen.
8. Outcomes joined to Events; H1 and the Explanatory track, whose code is written and tested before the freeze (`disprop hypotheses`).
9. Context-aware delivery and its field study (Ambient Intelligence), built alongside phase 6; the field study runs in the first earnings season once it and the app's live polling work.
10. Predictive track walk-forward, calibration and portfolio aggregation (Applied Machine Learning); the app switches to Impact ranges and the Prospective forecast log starts.
    Its feature tables hold no outcomes, so they are built alongside phase 6; its models wait for phase 8, since outcomes join Events only after the Pre-registration.
    Its code, from the feature tables to the comparisons, the portfolio ranges, the live forecasts and the app's Exposure and Track record, is written and tested before the freeze, on synthetic data.
11. Final holdout opened once; thesis written.

## 19. Thesis outline

The [skeleton](thesis/skeleton.md) holds the chapters with their sections, first sentences, figures and tables, and the [research on thesis writing](research/thesis-writing.md) the reasons for their order.

1. Introduction: one report and the companies behind it, the question, the findings, what is new.
2. Background and hypotheses: how news reaches prices and linked companies, networks from text, calibrated ranges, the Sign matrix, the plan fixed in advance.
3. Data: free sources, point-in-time discipline, who held which share, the Universe, Events and Day 0, returns and outcomes.
4. The company network (RQ1).
5. What a report says (RQ2).
6. How news spreads (RQ3): the Explanatory track and the Sign matrix.
7. Forecasting the impact (RQ4): calibrated ranges, with and without an autoencoder.
8. Can the results be trusted: the Final holdout, Masking and re-identification, placebos, other specifications.
9. The system: architecture, the live pipeline, the mobile app, context-aware delivery, the Prospective forecast log.
10. Discussion and limitations.
11. Conclusion and future work.

Appendices hold the [annotation guide](annotation-guide.md), the pre-registration, the language model's instructions, every estimate and how to repeat the study.
Notes for writing accumulate in [docs/thesis/notes.md](thesis/notes.md), under the same chapter numbers.

## 20. Limitations

- No human inter-annotator reliability, so no human accuracy ceiling; one author labels every item.
- The main Research model is weaker than the frontier, and without a frontier reference the gap is not measured.
- No analyst co-coverage or co-search network, and no comparison with commercial supply-chain databases.
- News outside SEC filings and earnings call content are unmodeled; headlines start only on 29 April 2026, so the robustness run against firms' own news reads their filings for every Event and their headlines only for the last months of the Final holdout.
- Results before the Training cutoff may carry lookahead, which is mitigated and measured but not eliminated.
- The sample starts with 2015 filings and 2017 Events, so the 2008 crisis is not covered.
- Daily windows cannot isolate an Event from same-day news or from linked firms' same-day Events, which flags and controls address only in part.
- Firms delisted before mandatory cover-page ticker tagging are partly missing, a survivorship gap that is measured.
- Unnamed counterparties are not identified, so Links to customers that filers keep anonymous are missing.
- Links run only between Listed firms, so shocks originating at private or unlisted foreign firms are not studied.
- Portfolio coverage is shown on synthetic portfolio families, not guaranteed for arbitrary portfolios.
- The delivery field study has a single participant.
- Personal-use data licenses mean others need their own accounts to reproduce the results.

## 21. Parameters fixed before the freeze

| Parameter | Value or rule |
|---|---|
| Passage filter recall target | At least 95% on the Gold set |
| Research model decision rule | Highest mean of Link extraction F1 and Channel classification macro-F1 on the development split; ties go to the smaller model |
| Gold set blind share | 20% of items labeled without the pre-fill |
| Link evidence expiry | 15 months without renewal |
| Dependency scale | The Supplier's in percent of revenue: the stated share, else 23 for its largest customer, 13 for a significant one and 6 for one mentioned, the median shares in XBRL concentration facts; the Customer's from 0.25 (mentioned) through 0.5 and 0.75 to 1 (sole source) (`disprop.dependency`) |
| Intensity weights for the Explanatory track | Magnitude 1, 2, 3 for minor, moderate, major; Novelty 1 for new and changed, 0.25 for reiterated |
| Control pair size tolerance | Within 0.5 in log market capitalization |
| Equivalence margin | One tenth of the mean absolute estimate across predicted-nonzero cells of the same role |
| Conformal calibration window | The most recent 12 months of resolved forecasts in the training period |
| Predictive track's tuning, autoencoder and tests | Listed in the [Pre-registration](preregistration.md#predictive-track) |
| Adaptive conformal step sizes | The grid 0.001, 0.002, 0.004, ..., 0.128, with weights and mixing set for intervals of 500 forecasts per Calibration group, as in Gibbs and Candès (2024) |
| Baseline range volatility half-life | 20 sessions: the lowest QLIKE loss of next-day variance forecasts among 10 to 120 sessions on the development sample's days without Events, 2021-2023 |
| Notification defaults (product only) | Holding Expected impact of at least 1% or 80% range width of at least 4%; portfolio Expected impact of at least 0.25% |
