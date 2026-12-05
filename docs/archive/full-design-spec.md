# Archived spec: the full design of Disclosure Propagation

Status: archived on 5 December 2026, superseded by the lean scope in [ADR-0022](../adr/0022-lean-scope.md) and the current [spec](../spec.md).
This is the full design before the lean scope, kept as the detailed source for the deferred items in [future-work.md](../future-work.md).
Its ADR links point to the current decisions; the ADRs as they stood for this design are in git history at commit `868e140`.
Its budget assumptions (Sharadar Prices, rented GPUs) were also replaced: all data is now free ([ADR-0003](../adr/0003-data-sources.md)).
Terms follow [CONTEXT.md](../../CONTEXT.md), where terms for deferred parts are kept in a separate section.

## 1. Purpose

Working title: *Shock propagation in text-derived company networks: event-driven, uncertainty-aware estimation of disclosure impact.*

The thesis tests whether the content of a corporate disclosure, not only the Source's own price reaction, determines how its impact propagates to linked firms.
It delivers that impact as two-sided Expected impacts with calibrated Impact ranges.
The primary claim concerns Transfer and calibrated impact, and Drift is a secondary hypothesis ([ADR-0001](../adr/0001-transfer-and-risk-not-alpha.md)).

### 1.1 Research questions

- **RQ1 (measurement).**
  Can evidence-grounded extraction from SEC filings build an accurate, point-in-time, typed and directed company network at universe scale?
  What does it capture that industry codes, input-output links, product similarity, return correlation, co-search and co-ownership miss?
- **RQ2 (shock content).**
  Can a disclosure's shocks be typed by Channel, quantity direction, Scope, timing and Novelty?
  Does that typing explain the Source's own reaction beyond the earnings surprise, the revenue surprise and the guidance change?
- **RQ3 (propagation).**
  Do disclosure shocks produce Transfer to linked firms beyond industry-wide movement, with sign and size governed by Channel, Scope, Target role, Dependency and Input specificity as the Sign matrix predicts?
  Does content still matter once the Source's own reaction is known?
- **RQ4 (calibrated impact).**
  Can Transfer and Drift be forecast at each Prediction moment as Impact ranges that keep their coverage in every Calibration group, including crises?
  Can they be aggregated into portfolio-level Hidden exposure?

### 1.2 Contribution

Typed propagation driven by disclosure content has so far been proposed only in simulation (Zhang 2026, arXiv 2607.10932).
LLM-built company networks have been measured without testing returns (arXiv 2607.15640).
This thesis joins measurement, content typing, propagation tests and calibrated forecasting on real data, judged on a lookahead-free Final holdout of about two years.

## 2. Scope

### 2.1 In scope

- Earnings Events and Material Events from SEC filings, including foreign private issuers' Form 6-K ([ADR-0002](../adr/0002-event-scope.md)).
- Narrow intraday windows with a daily fallback.
- Supply, Competition, Exposure and Ownership links ([ADR-0005](../adr/0005-link-types.md)).
- Direct Links and two-hop Path patterns, plus a one-to-four-hop depth ablation ([ADR-0008](../adr/0008-propagation-depth.md)).
- An Explanatory track and a Predictive track ([ADR-0013](../adr/0013-two-modeling-tracks.md)).
- A live pipeline and single-user mobile and web apps, including the Scenario explorer ([ADR-0018](../adr/0018-personal-deployment.md)).

### 2.2 Out of scope

- News, social media, earnings call transcripts and analyst consensus, for licensing reasons.
- Insider trades, activist stakes and securities offerings as Sources.
- Partnership, lender-borrower, technology, geographic, board-interlock and complementary-product links.
- Buy or sell signals, trading automation and portfolio optimization.
- Multi-user features, brokerage linking and public release.

## 3. Data

### 3.1 Sources

| Source | Content used | Coverage | Purpose |
|---|---|---|---|
| SEC EDGAR | 10-K, 10-Q, 20-F, 40-F, 8-K, 6-K and exhibits; acceptance timestamps; filer SIC codes from filing headers; company names with former names; Exhibit 21 subsidiaries | 2016 onward | Events, Links, Shock cards, entity master, industry history |
| SEC XBRL financial data | Concentration facts, cover-page shares outstanding, quarterly revenue and EPS | 2014 onward | Dependency checks, market capitalization, surprise measures, H1 fundamentals, figure checks |
| SEC Form 13F data sets; 13D and 13G filings | Holdings | 2016 onward | Ownership links, co-ownership baseline |
| SEC EDGAR log files | Co-search sessions | 2016-2017 and 2020-2025 | Co-search baseline |
| Sharadar Prices, 10 years | Daily prices including delisted stocks, SPY, corporate actions, historical S&P 500 membership; a securities master mapping tickers and permatickers to CIKs for every security ever listed | December 2016 onward | Returns, Universe, identifiers, market capitalization with XBRL shares |
| Alpaca Basic (free) | Consolidated (SIP) quotes, trades and minute bars including extended hours, without the latest 15 minutes | 2016 onward | Narrow windows, Early reaction, onset detection, spreads |
| Kenneth French data library | Daily Fama-French five factors and momentum | Full period | Drift abnormal returns |
| FRED | VIX and rates | Full period | Regime conditioning |
| BEA input-output tables; Harmonized System nomenclature; Pierce and Schott (2012) concordance | Commodity codes, industry flows, code mappings | Benchmark years | Market nodes, input-output baseline |
| GLEIF and Wikidata | Legal entities, aliases, dated parent relationships | Current, with dated relationships | External entities, aliases |
| Earnings-calendar API | Upcoming earnings dates | Live only | Pre-event moment and Network event calendar in the product |

Hoberg and Phillips distribute TNIC keyed by Compustat gvkey and without filing-date lags, and no free CIK mapping exists, so the product-similarity baseline is replicated from 10-K product descriptions with their published method (see 5.8).

### 3.2 Sample and Universe

- Events run from 2018-01-01 to the present, and Links are warmed up from 2016 filings ([ADR-0007](../adr/0007-evaluation-splits.md)).
- Listed firms are operating companies with SEC filings whose shares trade on NYSE, Nasdaq or NYSE American, including ADRs.
- Blank-check companies (SIC 6770), funds, ETFs, closed-end funds and over-the-counter stocks are excluded.
- Subsidiaries are merged into their listed parent.
- A Target qualifies for an Event if its price was at least $5 at the close before Day 0 and it traded on Day 0.
- Narrow windows additionally require a Priced window (4.3).
- A Target with its own Event inside the window is excluded from Transfer estimation and kept with a flag.
- A Target that delists inside a Drift horizon receives its final return; performance-related delistings without one receive an exchange-specific replacement return estimated from the sample's own performance delistings with known final prices, following Shumway (1997).
- Results are reported by size tercile, with a robustness run that includes stocks below $5.

### 3.3 Point-in-time model

- Every fact carries a Valid time and a Knowledge time, and corrections are appended, never overwritten ([ADR-0016](../adr/0016-data-storage.md)).
- Every as-of query filters on Knowledge time, which enforces Prediction moments in data.

### 3.4 Identifiers

| Node kind | Identifier |
|---|---|
| Listed firm | SEC CIK for the firm; Sharadar permaticker for its share classes; returns from the primary class |
| External entity | GLEIF LEI if one exists, else a Wikidata ID, else an internal ID |
| Market node | 6-digit HS code for goods or BEA detail commodity code for services, each with its BEA parent |

## 4. Events and outcomes

### 4.1 Event definitions

- An Earnings Event is the first 8-K Item 2.02 or 6-K disclosure of a fiscal period's results, flagged as scheduled or preliminary.
- Any 8-K containing Item 2.02 is an Earnings Event, and its other items are part of its content.
- A Material Event is an unscheduled 8-K or 6-K whose content the materiality step classifies as material.
- Candidate items for Material Events are 1.01, 1.02, 1.03, 1.05, 2.04, 2.05, 2.06, 3.01, 4.02, 5.01, 5.02 (CEO and CFO changes only), 7.01 and 8.01, plus all 6-K filings ([ADR-0006](../adr/0006-shock-taxonomy.md)).
- Items 2.01, 2.03, 3.02, 3.03, 4.01, 5.03, 5.07 and exhibit-only filings are excluded as routine or already anticipated.

### 4.2 Day 0 and disclosure time

- The disclosure time of an Earnings Event is its EDGAR acceptance timestamp in US Eastern time.
- Disclosure before 09:30 on a trading day, or during regular trading hours, makes that day Day 0; disclosure at or after 16:00, or on a non-trading day, makes the next trading day Day 0.
- A Material Event's Day 0 is its Event date, or the next trading day if the Event date is not one, and its daily Announcement window runs through the filing day (one day later if accepted at or after 16:00); its Filing lag is recorded.
- A foreign private issuer's Day 0 is the first US trading session after the earlier of its home-market release time, when the 6-K states it, and its EDGAR acceptance.
- Newswire releases can precede EDGAR acceptance by minutes, so the Narrow window starts at the reaction onset: the first minute within the 30 minutes before acceptance in which the Source's quote updates or volume exceed the 99th percentile of its preceding trading day, or one minute before acceptance if no such minute exists.
- Onset detection uses activity rather than returns so that the window is not chosen by the outcome.

### 4.3 Abnormal returns and windows

- Announcement-window abnormal returns use a market model with SPY as the market.
- Betas are estimated over trading days −250 to −21 relative to Day 0 with at least 120 valid days, using Dimson (1979) betas with one lead and one lag to correct for infrequent trading.
- Intraday abnormal returns use quote midpoints: the window's midpoint return minus beta times SPY's midpoint return over the same interval.
- Drift abnormal returns use the Fama-French five factors plus momentum, estimated over the same window.
- Industry co-movement stays inside the outcome and is handled in the test design ([ADR-0013](../adr/0013-two-modeling-tracks.md)).
- A Narrow window counts as a Priced window for a stock only if both endpoints have a quote within the previous 5 minutes and a relative spread below the spread cap (section 21).

| Outcome | Window |
|---|---|
| Source reaction | The Announcement window |
| Transfer, daily | Day 0; Day 0 to +1 as robustness; for a Material Event with Filing lag above zero, Event date through the filing |
| Transfer, narrow | Reaction onset to 60 minutes after the disclosure time, within the session it lands in |
| Early reaction window | The Source's first 30 minutes after onset |
| Remaining Transfer | From the end of the Early reaction window to the Day 0 close |
| Drift | Cumulative abnormal return over Days +1 to +5 and +1 to +20 |

### 4.4 Prediction moments

| Prediction moment | Added information | Predicted outcomes | Applies to |
|---|---|---|---|
| Pre-event | Price history, volatility, network, Event calendar, past reactions | Source reaction; Transfer | Scheduled Earnings Events |
| Release | Shock card, surprise measures | Source reaction; Transfer | Earnings Events; Material Events with Filing lag zero |
| Early reaction | The Source's Early reaction window abnormal return | Remaining Transfer | Sources with a Priced Early reaction window |
| Post-reaction | The Source's full reaction; Targets' Day 0 moves | Drift | All Events |

Every input must have a Knowledge time before its Prediction moment ([ADR-0004](../adr/0004-nested-prediction-moments.md)).

## 5. Company network (RQ1)

### 5.1 Link attributes

These rules seed the annotation guide.

| Link | Attribute | Values and rule |
|---|---|---|
| Supply | What flows | Goods, services, IP license, distribution |
| Supply | Supplier's Dependency on the Customer | Revenue share when disclosed; otherwise largest customer, significant customer, or mentioned |
| Supply | Customer's Dependency on the Supplier | Sole source, limited sources, one of several, or mentioned |
| Supply | Input specificity | Specific if the text says custom, proprietary, sole or single source, qualified supplier, lengthy qualification, or designed for the Customer; generic if commodity, standard, readily available, or multiple sources; otherwise unknown |
| Competition | Prominence | Named as a principal competitor, or listed among several |
| Exposure | Role | Buys the Market node as an input, or sells into it |
| Exposure | Prominence | Principal input or market, or mentioned |
| Ownership | Stake | Share of outstanding shares; Dependency is stake value divided by the owner's market capitalization |
| All | Identification | Explicit, from earlier filings, from the counterparty's filings, from XBRL, from an agreement exhibit, or Inferred link |
| All | Confidence | Agreement between extraction and the second-pass verifier |

### 5.2 Documents

| Document | Sections | Yields |
|---|---|---|
| 10-K, 20-F, 40-F | Business description including customer, supplier, raw-material and competition subsections; risk factors; MD&A; concentration and segment notes | Supply, Competition and Exposure links; Dependency; Input specificity |
| 10-Q | Concentration notes, MD&A, updated risk factors | Dependency updates; new or ended relationships |
| 8-K Items 1.01 and 1.02 | Agreement text | Dated starts and ends |
| Exhibit 10 material contracts | First pages: parties and agreement type | Supply, license and distribution links with signing dates |
| XBRL concentration facts | Structured | Revenue shares, sometimes named |
| 13F, 13D, 13G; equity-method notes | Structured or short text | Ownership links |


### 5.3 Extraction pipeline

1. Sectioning starts from the open-source edgar-crawler toolkit and EDGAR-CORPUS, extended to 20-F, 40-F and recent years.
2. A high-recall filter (keywords, organization-name recognition, similarity to relation descriptions) selects candidate passages, and its recall is measured on fully annotated Gold set filings with a target of at least 95%.
3. The main Research model extracts Link records per passage as structured output, including a quote.
4. Quotes are string-matched against the passage, and records that fail are dropped.
5. The verifier model independently checks whether the quote supports the record's type and direction, and the agreement becomes its confidence.
6. Counterparties are resolved (5.4) and unnamed ones go through the cascade (5.5).
7. Link records from both firms' filings are aggregated into Links with Dependency per side (5.7).

### 5.4 Entity resolution

- Aliases come from SEC names with dated former names, each year's Exhibit 21, Wikidata and GLEIF aliases, and a curated list of government buyers.
- Parent relationships from Wikidata or GLEIF are used historically only when they carry dates.
- Matching normalizes names, generates date-valid candidates by exact, alias and fuzzy lookup, and lets the Research model choose among the candidates or answer "none".
- Self-links are dropped, and Links are never inherited through mergers.

### 5.5 Unnamed counterparties

- An unnamed counterparty is identified first from point-in-time evidence: the firm's earlier filings, the counterparty's own filings, XBRL concentration members or agreement exhibits, each with a Verified quote and a unique candidate ([ADR-0010](../adr/0010-unnamed-counterparties.md)).
- For Events after the Training cutoff only, the main Research model may identify it from background knowledge, producing an Inferred link with a confidence score.
- Anything still unidentified is kept as an Unnamed dependency on the firm.
- Later disclosures that name a counterparty grade earlier inferences but never feed them.

### 5.6 Market node mapping

- Goods map to 6-digit HS codes by hierarchical classification from chapter to heading to subheading, with candidates retrieved by similarity to official code descriptions and checked by the verifier.
- Services map to BEA detail commodity codes.
- Every HS code rolls up to its BEA parent through the Pierce and Schott (2012) concordance.
- Mapping accuracy is measured on the Gold set at each level.

### 5.7 Aggregation and Validity periods

- A Link's Validity period starts at the Knowledge time of its earliest supporting filing.
- It ends when neither firm's next annual report re-confirms it, at an 8-K Item 1.02 termination, or when either firm delists or merges.
- Evidence not renewed within 15 months expires.
- When both firms disclose the same relationship, the Link keeps both sides' Dependency.

### 5.8 Baseline networks

| Baseline | Construction, as of each date |
|---|---|
| Industry | Same SIC three-digit code as of each date, from EDGAR filing headers; four-digit as robustness |
| Input-output | Firm pairs whose BEA industries exchange at least a fixed share of inputs, following Menzly and Ozbas (2010) |
| Product similarity | Replication of Hoberg and Phillips TNIC: cosine similarity of product vocabulary in 10-K business descriptions, calibrated to SIC three-digit granularity and lagged to filing dates |
| Return correlation | Each firm's top 10 and top 20 partners by trailing 252-day return correlation as of Day −21 |
| Co-search | Each firm's top 10 co-searched firms per year from EDGAR logs, lagged one year (Lee, Ma and Wang 2015), where logs exist |
| Co-ownership | Each firm's top 10 partners by common institutional ownership from 13F (Anton and Polk 2014) |

### 5.9 Path patterns

- Path patterns are the upstream chain, downstream chain, horizontal via a shared Customer, horizontal via a shared Supplier, and the messenger route through a Market node.
- Path weight is the product of the Dependencies along the path, with ordinal levels mapped to numbers (section 21), multiplied by the damping log(N / (1 + n)) of the intermediate node, where n is the number of Universe firms linked to it.
- Ownership links are never part of a path.

## 6. Shock cards (RQ2)

### 6.1 Inputs and Masking

- The disclosure: the 8-K body and all exhibits, or the 6-K.
- The Source's previous comparable disclosure: the previous earnings release, or the latest earnings release as context for Material Events.
- The Source's prior guidance values from its previous Shock card.
- The Source's name, ticker and brand names are masked in all inputs, and counterparty names stay visible.

### 6.2 Pipeline

1. Parse the disclosure into narrative and tables.
2. Extract Reported figures from tables, each confirmed to appear verbatim and cross-checked against the filer's XBRL facts.
3. Split the narrative into Shock statements, each with a Verified quote.
4. Type each statement, with the previous disclosure in context for Novelty.
5. Let the verifier independently re-type Channel and quantity direction; agreement becomes confidence.
6. Resolve counterparties (5.4).
7. For non-earnings filings, classify materiality and Material Event type; routine filings stop here.

### 6.3 Shock statement fields

| Field | Values | Rule |
|---|---|---|
| Channel | One of eleven (below) | The economic quantity the statement is about |
| Quantity direction | Up, down, or not applicable | Movement of the Channel's quantity, independent of whether it is good for the Source |
| Tone | Positive or negative for the Source | How the statement bears on the Source's value |
| Scope | Firm-specific, market-wide, economy-wide | Market-wide only if the statement attributes the cause to the industry, the end market, customers' markets or a named input market; economy-wide only if it attributes it to macro conditions; otherwise firm-specific |
| Market node | HS or BEA code, when market-wide and identifiable | Required for the messenger route |
| Timing | Realized or forward-looking | Forward-looking if it concerns future periods, including guidance |
| Novelty | New, changed, reiterated | Against the previous disclosure: new if it had no statement on the same Channel and subject; changed if it did with a different direction, magnitude or value; otherwise reiterated |
| Magnitude | Minor, moderate, major, plus stated numbers | Major if a stated change is at least 10% or a guidance midpoint moves at least 5%, or the statement calls it significant or material; moderate if a stated change is 3-10%; otherwise minor |
| Counterparties | Firms or Market nodes with roles | Resolved through 5.4 |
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

- SUE is the change in EPS from the same quarter a year earlier, divided by the standard deviation of that change over the prior eight quarters, requiring at least six of them (Bernard and Thomas 1990; Livnat and Mendenhall 2006).
- Revenue surprise uses the same construction on revenue (Jegadeesh and Livnat 2006).
- Quarterly EPS and revenue histories come from the XBRL facts of earlier filings, as of each Knowledge time.
- Guidance change is the new guidance midpoint minus the prior midpoint, divided by the absolute prior midpoint, per item and horizon, with flags for initiated and withdrawn guidance (Hand, Laurion, Lawrence and Martin 2022).

### 6.5 Event-level features

- For each Channel, Scope and timing combination, the net signed intensity is the sum over its statements of the quantity-direction sign times a magnitude weight times a Novelty weight times confidence.
- The Explanatory track uses fixed weights set before the freeze (section 21).
- The Predictive track receives the raw components and learns their weights within each training window.
- Statement counts per combination, direct counterparty mentions per counterparty, and mean confidence are also features.
- The product's readable shock card is rendered from the typed statements and their quotes, never from free-text summaries.

### 6.6 Materiality

- Candidate non-earnings filings, pre-filtered by item, are classified as material or routine with a Material Event type.
- The classification is validated on the Gold set's materiality component.

## 7. Sign matrix

The Sign matrix gives the predicted sign of Transfer for a Source shock in the stated direction; the opposite direction flips every sign.
"0" predicts no effect and is tested for equivalence; "?" makes no prediction and is tested two-sided as exploratory.
Economy-wide statements carry no Link-specific prediction, because the market model removes market-wide movement.
Exposure columns apply only to market-wide statements that name a Market node.

| Channel and Quantity direction | Scope | Supplier | Customer | Competitor | Exposure seller | Exposure buyer | Basis |
|---|---|---|---|---|---|---|---|
| Demand down | Firm-specific | − | 0 | + | n/a | n/a | Cohen and Frazzini 2008; Lang and Stulz 1992 |
| Demand down | Market-wide | − | − | − | − | ? | Contagion |
| Supply down | Firm-specific | − | −, stronger with Input specificity | + | n/a | n/a | Barrot and Sauvagnat 2016 |
| Supply down | Market-wide | ? | − | + | + | − | Shortage pricing |
| Input cost up | Firm-specific | ? | ? | + | n/a | n/a | Source disadvantaged |
| Input cost up | Market-wide | ? | ? | − | + | − | Shared input prices |
| Pricing down | Firm-specific | ? | + | − | n/a | n/a | Cheaper inputs; price pressure |
| Pricing down | Market-wide | ? | + | − | − | + | Market prices |
| Inventory down | Firm-specific | − | 0 | ? | n/a | n/a | Bullwhip |
| Inventory down | Market-wide | − | ? | − | − | ? | Bullwhip |
| Investment down | Any | − | 0 | ? | − | ? | Capital-goods suppliers |
| Financial condition down | Firm-specific | − | − | ? | n/a | n/a | Hertzel et al. 2008; Lang and Stulz 1992 |
| Financial condition down | Market-wide | − | − | − | ? | ? | Contagion |
| Corporate control: Source acquired | n/a | − | 0 | + | n/a | n/a | Fee and Thomas 2004; Song and Walkling 2000 |
| Corporate control: Source acquires a Competitor | n/a | − | ? | + | n/a | n/a | Fee and Thomas 2004; Eckbo 1983 |
| Reporting integrity | n/a | ? | ? | − | n/a | n/a | Gleason, Jenkins and Johnson 2008 |
| Regulation up | Firm-specific | 0 | ? | + | n/a | n/a | Competitive effect |
| Regulation up | Market-wide | ? | ? | − | − | ? | Shared burden |
| Idiosyncratic | Any | 0 | 0 | 0 | 0 | 0 | Negative control |

### 7.1 Two-hop predictions

- A first hop induces a Channel at the intermediate firm: a Supplier hit by the Source's Demand, Inventory or Investment moving down experiences Demand down; a Customer hit by Supply down with specific inputs experiences Supply down; a Customer hit by Pricing up experiences Input cost up.
- The second hop applies the Sign matrix to that induced Channel with firm-specific Scope.
- This yields "−" for the upstream chain under Demand, Inventory or Investment shocks, "−" for the downstream chain and for the horizontal route via a shared Customer under Supply shocks, and no prediction for the horizontal route via a shared Supplier.

### 7.2 Equivalence tests

- Cells predicting "0" are tested with two one-sided tests.
- The margin is one tenth of the mean absolute estimate across the predicted-nonzero cells of the same role, a rule fixed before the freeze.

## 8. Research models

- The main Research model is chosen by a pre-registered comparison on the Gold set test split among open-weights models with documented early cutoffs, with gpt-oss-120b (cutoff June 2024) expected and Claude Opus 5.5 as the quality reference ([ADR-0011](../adr/0011-research-models.md)).
- The open model is used unless it trails the reference by more than 5 F1 points on Link extraction or Channel classification, and gaps are reported field by field.
- Fine-tuning with LoRA is allowed only on individually human-decided Gold set development labels.
- The verifier comes from a different family with a cutoff no later than August 2024 (Llama 4 Scout or Gemma 3 27B, chosen in the same comparison).
- Every model whose outputs feed features or results, including the passage-filter embedding model, the embedding model for the content comparison and the FinBERT sentiment baseline, must have a cutoff documented or bounded by its release date no later than August 2024.
- The Labeling panel and the quality reference are exempt because their outputs only measure accuracy and never become features or fine-tuning labels.
- The Final holdout therefore starts in November 2024, three months after the latest cutoff.
- Models are served with vLLM in batch-invariant mode on H100-class GPUs, and the content-addressed output cache is the record ([ADR-0017](../adr/0017-pipeline-and-reproducibility.md)).
- ChronoBERT encoders with yearly cutoffs are fine-tuned for Channel and quantity direction on labels without outcome knowledge (human-decided Gold set labels and statements from the three months after the Training cutoff) for the replication in HL ([ADR-0009](../adr/0009-lookahead-controls.md)).

## 9. Gold set and RQ1 validation

### 9.1 Gold set

| Component | Unit | Size |
|---|---|---|
| Fully annotated filings | Annual reports, every relationship in the relevant sections | 200 |
| Precision audit | Extracted Link records | 1,000 |
| Shock cards | Events, fully annotated | 300 |
| Materiality | Candidate Material Event filings | 500 |

- Sampling is stratified by era (2016-2019, 2020-2022, 2023 to the Training cutoff, holdout period), sector, size tercile and filer type, and the audit sample also by confidence, identification and Link type ([ADR-0012](../adr/0012-gold-set.md)).
- The split is 30% development for prompts and fine-tuning and 70% frozen test.
- Labels come from a Labeling panel of two non-Anthropic frontier models under the annotation guide's rules.
- The author adjudicates every disagreement and checks a Consensus audit of about 200 agreed items.
- Panel disagreement rates, test-retest stability under prompt perturbation and construct-validity checks serve as ambiguity signals, and ambiguous fields are coarsened before the full corpus runs.
- Construct-validity checks during taxonomy design use only development-split Events, which are then excluded from H2b, so no outcome data from the analysis sample is seen before the freeze.

### 9.2 Evaluation layers

| Layer | Measures |
|---|---|
| Intrinsic accuracy | Precision, recall and F1 of Link records and Links by type, direction and counterparty; Dependency, entity and Market node accuracy; filter recall; per stratum with bootstrap intervals |
| External agreement | Revenue shares against XBRL; Competition links against product similarity; Supply links between industries against BEA input-output flows |
| Unique coverage | Share of Links absent from each baseline network; overlap statistics |
| Fundamental co-movement (H1) | Supplier sales growth regressed on Customer sales growth in the same quarter, with industry-by-quarter fixed effects, against Control pairs, with a Dependency interaction |

## 10. Explanatory track

- The unit is a Source Event and Target pair, covering Links by role, Path patterns and Control pairs.
- Each linked pair gets up to three Control pairs: firms in the Target's SIC three-digit industry on Day 0, with no Link or Path pattern to the Source and no Ownership link, passing the Target filters, without their own Event in the window, nearest in log market capitalization within the tolerance in section 21.
- The outcome is Transfer (narrow where Priced, else daily) or Drift.
- Regressors are signed intensities for each Channel, Scope and timing interacted with Target role, Dependency and, for Supply shocks reaching Customers, Input specificity.
- Controls are the Source's own reaction interacted with role, Ownership pass-through (stake times the Source's reaction), baseline-connection indicators, and Target size, beta and liquidity.
- Industry-by-Day-0 fixed effects absorb industry-wide movement, so effects are identified against Control pairs.
- Standard errors are clustered by Day 0 date and by Target (Petersen 2009).
- Sign matrix cells are tested one-sided where predicted, with false-discovery-rate control; "?" cells are two-sided and exploratory; "0" cells use equivalence tests; headline claims require t > 3 (Harvey, Liu and Zhu 2016).
- The nested content test compares the Source-reaction-only model with the model adding content, at Early reaction and Post-reaction, by joint Wald tests and by walk-forward out-of-sample gain.
- A hierarchical model with partial pooling across Channels reports the full matrix as a robustness view.
- Placebos are Rewired placebos, Control pairs and Pseudo-Events.
- Lookahead tests compare effects before the Training cutoff with the Final holdout, include the lookahead-propensity covariate (Gao, Jiang and Yan 2025) and the re-identification rate, and re-estimate core effects with ChronoBERT labels.

## 11. Predictive track

### 11.1 Targets

Quantiles at 5, 10, 25, 50, 75, 90 and 95% of the outcome predicted at each Prediction moment (4.4).

### 11.2 Features

| Group | Features |
|---|---|
| Target | Size, beta, 60-day idiosyncratic volatility, liquidity, past own reaction magnitudes, sector, past Transfer from the same Source, Link count, Unnamed dependency share |
| Source | Size, volatility, past reaction magnitudes, Event class and type, Filing lag, preliminary flag, disclosure time of day |
| Content (Release onward) | Shock card features, surprise measures |
| Prices (Early reaction onward) | The Source's Early reaction window return; at Post-reaction, the Source's full reaction and the Target's Day 0 move |
| Link and path | Type, role, Dependency on both sides, Input specificity, identification, confidence, Link age, Path pattern and weight, direct mention in the Event, baseline-connection indicators |
| Regime and calendar | VIX, 20-day market realized volatility, Events per week, calendar effects |

### 11.3 Models

- Baselines are a volatility-scaled zero-mean distribution, the Source reaction times return correlation, and the average Transfer to industry peers.
- The main model is gradient-boosted quantile regression (LightGBM, pinball loss).
- The linear quantile twin uses the same features with only the theory's interactions and is preferred if it matches the main model.
- The relational graph network (R-GCN, typed Links, Shock card as message) runs only the one-to-four-hop depth ablation against Rewired placebos.
- Baseline networks and content representations (none, FinBERT sentiment, the taxonomy, raw text embeddings) are swappable inputs to the main model.
- Hyperparameters are tuned on the last training year of each fold with a fixed search budget, and crossing quantiles are rearranged (Chernozhukov, Fernández-Val and Galichon 2010).
- The product uses the model with the lowest walk-forward pinball loss, confirmed once on the Final holdout.
- Every forecast carries TreeSHAP attributions for the tree models.

## 12. Calibration and portfolio impact

- Quantiles are calibrated with conformalized quantile regression on the most recent 12 months of resolved forecasts within each fold's training period ([ADR-0014](../adr/0014-calibrated-risk.md)).
- Calibration is separate per Calibration group: VIX tercile, Event class, size tercile and Target role.
- Adaptive conformal inference updates the miscoverage level online through each walk-forward year with the step size in section 21.
- The product shows the Expected impact with 80% Impact ranges and 95% stress ranges.
- Research reports coverage at 50, 80, 90 and 95% per group, interval width, the interval score and pinball loss.
- Portfolio Impact ranges add a joint bootstrap of whole-Event residual vectors across Targets, drawn from historical Events of the same class, Source size tercile and regime.
- The Network event calendar sums Pre-event forecasts over the coming five trading days and resamples whole Day 0 dates' residual matrices to keep same-day correlation.
- Portfolio coverage is evaluated on random, sector-concentrated and index-like synthetic portfolios.
- Every forecast shows the Track record of its Calibration group.

## 13. Evaluation protocol

- Walk-forward evaluation predicts each year from 2021 with expanding training windows of at least three years and a 20-trading-day embargo.
- The Final holdout covers Events from November 2024 onward and is opened exactly once with frozen models.
- Forecast comparisons use Diebold-Mariano tests and the Model Confidence Set (Hansen, Lunde and Nason 2011).
- Coverage uses Kupiec (1995) and Christoffersen (1998) tests per Calibration group.
- The hypotheses are in [docs/preregistration.md](../preregistration.md), frozen by a tagged commit after the network and Shock cards are built and intrinsically validated, and before any outcome is joined to Events ([ADR-0015](../adr/0015-preregistration.md)).
- Every pre-registered hypothesis is reported, and anything added after the freeze is labeled post hoc.

## 14. Data engineering

- Raw files are immutable and content-addressed; Staged, Features and Results are DuckLake tables computed with DuckDB and Polars; PostgreSQL serves only the app ([ADR-0016](../adr/0016-data-storage.md)).
- Dagster asset groups are ingestion, entity master, Events and windows, returns, network extraction, entity resolution, Market nodes, baseline networks, Shock cards, features, explanatory models, predictive models, calibration, evaluation, serving publication and live sensors ([ADR-0017](../adr/0017-pipeline-and-reproducibility.md)).
- Partitions are per filing for extraction, per Event for features and per year for walk-forward.
- Asset checks cover schema, value ranges, coverage (quote coverage per window, price sanity, Link record fields) and leakage, and failures block downstream assets.
- Leakage tests assert that no feature row has a Knowledge time later than its Prediction moment.
- Every result carries a Run manifest.
- Intraday quotes are fetched per Narrow window and cached in Raw; minute bars may be fetched for the whole Universe.
- Development uses a sampled dataset (about 50 firms over three years) with the same code and configuration.

## 15. Live system

- New filings are detected by polling EDGAR's Latest Filings feed every 30 to 60 seconds within SEC fair-access limits ([ADR-0019](../adr/0019-live-pipeline.md)).
- The same Dagster assets process them, with Research models in the same vLLM image on serverless H100 GPUs.
- Release-moment outputs target 15 minutes from acceptance, and Early reaction outputs 30 minutes from the end of the window, at the 95th percentile.
- Intraday prices come from Alpaca's consolidated feed, delayed by 15 minutes on the free plan, and end-of-day prices from Sharadar.
- Upcoming earnings dates come from an earnings-calendar API with a history-based fallback labeled as estimated.
- New annual, quarterly and agreement filings update Links in a nightly batch.
- Deployed models stay frozen with online recalibration; retraining creates a logged model version shown in the app.
- Every live forecast is written to the Prospective forecast log before its outcome exists, with a daily hash committed to git.
- Monitoring covers pipeline failures, filings missing against the EDGAR daily index, coverage drift per Calibration group and latency.

## 16. Product

### 16.1 Mobile

| Screen | Contents |
|---|---|
| Holdings and watchlist | Next relevant Event per stock with its date (marked estimated when applicable), Expected impact and 80% Impact range, current Prediction moment |
| This week | Network event calendar with the portfolio's weekly Impact range and top contributors |
| Event detail | Shock card with quotes, the Source's forecast against its actual reaction, a "spreads to" list with Impact ranges, the one-hop graph, and the forecast timeline across Prediction moments |
| Stock detail | Links by role and identification, recent own and linked Events, Hidden exposure sources, Track record |
| Exposure | Hidden exposure by Source, Channel, and favorable or unfavorable |
| Settings | Notification thresholds, quiet hours, model version, data notes |

### 16.2 Web

| Screen | Contents |
|---|---|
| Network explorer | Filters, as-of date slider, Link evidence with filing links, two-hop path finder |
| Event explorer | Search, disclosure with highlighted quotes, Reported figures and surprises, forecasts against outcomes per Target and moment, attributions, Narrow-window chart |
| Portfolio analytics | Hidden exposure in depth with per-holding contributions |
| Scenario explorer | Hypothetical Shock cards run through the predictive models, labeled as outside the evaluated distribution |
| Methodology | Calibration by group and over time, model comparisons, Sign matrix results, depth ablation, holdout against pre-cutoff results, extraction accuracy, Prospective forecast log browser |
| Adjudication | The Gold set work queue with both panel labels, rationales, quote and rule |

### 16.3 Behavior

- Holdings are entered manually as tickers and share counts.
- Notifications fire on a Release at a held or watched stock, on a Release at an unheld linked Source whose impact on the portfolio crosses a threshold, on Early reaction updates that shift a holding's Expected impact materially, and as a daily post-close digest of Drift outlooks.
- Product language uses Expected impact, Impact range, upside, downside and exposure, never buy, sell or price target, and Drift is always shown next to its Impact range ([ADR-0018](../adr/0018-personal-deployment.md)).
- The stack is FastAPI with generated TypeScript clients, an Expo mobile app with a Skia-drawn graph, and a Vite React web app with Sigma.js and ECharts ([ADR-0020](../adr/0020-application-stack.md)).

## 17. Deployment

- One dedicated Linux server runs everything except GPUs under Docker Compose ([ADR-0021](../adr/0021-deployment.md)).
- GPUs are rented hourly for backfills and used serverless for live inference.
- Raw data is backed up to object storage, with nightly backups of the DuckLake catalog and PostgreSQL.
- The API and web app are reachable only over a Tailscale private network with a device token.
- Push notifications carry only the Event and its Expected impact.
- iOS installs use TestFlight; CI runs on GitHub Actions once a private remote exists.

## 18. Build order

Phases are ordered by dependency only.

1. Repository scaffolding: Python and TypeScript workspaces, tooling, asset-check and leakage-test harness.
2. Point-in-time foundation: EDGAR, XBRL and Sharadar ingestion, entity master, Universe, Events with Day 0, daily abnormal returns, development sample.
3. Gold set tooling: annotation guide, Labeling panel runs, the Adjudication page.
4. Research model comparison, model selection, vLLM serving and the output cache.
5. Company network over the full corpus: extraction, entity resolution, unnamed counterparties, Market nodes, Ownership links, baseline networks, intrinsic RQ1 evaluation.
6. Shock cards over the full corpus: figures, statements, typing, materiality, surprise measures, ChronoBERT labels.
7. Intraday windows: onset detection, quote fetching, Priced windows.
8. Pre-registration completed and frozen.
9. Outcomes joined to Events; H1 and the Explanatory track.
10. Predictive track walk-forward, calibration and portfolio aggregation.
11. API, mobile and web apps on frozen models.
12. Live deployment and the start of the Prospective forecast log, as early as models are frozen, so the forward test runs as long as possible.
13. Final holdout opened once; thesis written.

## 19. Thesis outline

1. Introduction: problem, claim, research questions, contributions.
2. Background: economic links, information transfer, production networks, text-based networks, LLM lookahead, graph models for stocks, conformal prediction.
3. Data and point-in-time engineering: sources, bitemporal model, Universe, Events, Day 0 and outcomes.
4. Measuring the company network (RQ1).
5. Typing disclosure content (RQ2).
6. Propagation: the Sign matrix and explanatory results (RQ3).
7. Forecasting calibrated impact (RQ4).
8. Lookahead and robustness: Final holdout, ChronoBERT replication, placebos, depth ablation.
9. The system: architecture, live pipeline, apps, Prospective forecast log.
10. Discussion, limitations and future work.

Appendices hold the annotation guide, the Sign matrix, the pre-registration, the Research model comparison and the data dictionary.

## 20. Limitations

- No human inter-annotator reliability, so no human accuracy ceiling.
- No analyst co-coverage network; co-search has a gap from mid-2017 to mid-2020.
- No comparison with commercial supply-chain databases.
- News outside SEC filings and earnings call content are unmodeled.
- The main Research model is weaker than the frontier, with the gap measured and capped.
- Inferred links exist only after the Training cutoff and go stale in live use.
- Results before the Training cutoff may carry lookahead, which is mitigated and measured but not eliminated.
- The sample starts with 2016 filings and 2018 Events, so the 2008 crisis is not covered and 2020 appears only in training.
- Narrow windows cover mainly liquid stocks; small caps, and delisted stocks without intraday history at Alpaca, fall back to daily windows.
- Live Early reaction forecasts use consolidated prices delayed by 15 minutes.
- Market node mapping adds classification noise.
- Portfolio coverage is shown on synthetic portfolio families, not guaranteed for arbitrary portfolios.
- External entities are never Sources, so shocks originating at private or unlisted foreign firms are not studied.
- Personal-use data licenses mean others need their own subscriptions to reproduce the results.

## 21. Parameters fixed before the freeze

| Parameter | Value or rule |
|---|---|
| Passage filter recall target | At least 95% on the Gold set |
| Research model decision rule | Open model unless it trails the reference by more than 5 F1 points |
| Link evidence expiry | 15 months without renewal |
| Ordinal Dependency mapping | Numeric scale per level, set on the development split |
| Path damping | log(N / (1 + n)) of the intermediate node |
| Intensity weights for the Explanatory track | Magnitude 1, 2, 3 for minor, moderate, major; Novelty 1 for new and changed, 0.25 for reiterated |
| Priced window freshness | A quote within 5 minutes at both endpoints |
| Priced window spread cap | Set from the distribution of relative spreads in the development sample |
| Onset threshold | 99th percentile of the Source's quote updates or volume on the preceding trading day |
| Control pair size tolerance | Within 0.5 in log market capitalization |
| Equivalence margin | One tenth of the mean absolute estimate across predicted-nonzero cells of the same role |
| Conformal calibration window | The most recent 12 months of resolved forecasts in the training period |
| Adaptive conformal step size | Fixed on the development sample before the freeze |
| Notification defaults (product only) | Holding Expected impact of at least 1% or 80% range width of at least 4%; portfolio Expected impact of at least 0.25% |
