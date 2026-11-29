# Disclosure Propagation

How the content of a company's disclosure reaches other companies through economic links, and what that means as favorable or unfavorable impact for a stock or portfolio.

## Language

### Events

**Event**:
A dated corporate disclosure filed with the SEC that serves as the unit of analysis, either an Earnings Event or a Material Event.
_Avoid_: News, announcement, corporate event

**Earnings Event**:
The first disclosure of a fiscal period's results, flagged as scheduled or preliminary.
_Avoid_: Earnings announcement, earnings release, EA

**Material Event**:
An unscheduled disclosure whose content is classified as material.
_Avoid_: 8-K event, corporate action

**Event date**:
The date on which the filer states the underlying occurrence took place.
_Avoid_: Report date, period of report

**Filing lag**:
The number of business days between an Event date and the filing of the disclosure.
_Avoid_: Filing gap, filing delay

**Day 0**:
The first trading session in which the market could react to an Event.
_Avoid_: Event day, announcement day

### Content

**Shock card**:
The structured representation of one Event's content: its event-level fields, reported figures and Shock statements.
_Avoid_: Event summary, digest

**Reported figures**:
The numbers an Event discloses, such as earnings per share, revenue and guidance ranges, each confirmed to appear verbatim in the disclosure.
_Avoid_: Financials, metrics

**Shock statement**:
One economic claim in a disclosure, typed by Channel, Quantity direction, Tone, Scope, timing, Novelty and magnitude, and backed by a verbatim quote.
_Avoid_: Signal, sentiment, finding

**Channel**:
The economic quantity a Shock statement is about: Demand, Supply, Input cost, Pricing, Inventory, Investment, Financial condition, Corporate control, Reporting integrity, Regulation or Idiosyncratic.
_Avoid_: Category, topic, shock type

**Quantity direction**:
Whether the economic quantity of a Shock statement's Channel moves up or down, regardless of whether that is good for the Source.
_Avoid_: Direction, sign

**Tone**:
Whether a Shock statement bears positively or negatively on the Source's value.
_Avoid_: Sentiment, polarity

**Scope**:
Whether a Shock statement concerns only the Source, a whole market, or the whole economy.

**Novelty**:
Whether a Shock statement is new, changed or merely reiterated relative to the Source's previous disclosure.

**Sign matrix**:
The pre-registered predicted sign of Transfer for each combination of Channel, Quantity direction, Scope and Target role.
_Avoid_: Hypothesis table

### Network

**Listed firm**:
An operating company with SEC filings whose shares trade on a US national exchange, including foreign issuers' US listings.
_Avoid_: Public company, stock

**External entity**:
A counterparty named in filings that has no SEC filings or US listing; Links can run through it, but it is never a Source or Target.
_Avoid_: Private company, non-public node

**Universe**:
The Listed firms eligible as Sources and Targets on a given date.
_Avoid_: Coverage, investable set

**Link**:
A dated, typed economic connection from a firm to another firm or to a Market node, backed by filing evidence.
_Avoid_: Edge, relationship, connection

**Supply link**:
A directed Link from a firm that provides goods, services, licensed IP or distribution to the firm that receives them.

**Competition link**:
A symmetric Link between firms that sell into the same market.
_Avoid_: Peer link, rivalry

**Exposure link**:
A Link from a firm to a Market node that the firm buys from or sells into.

**Ownership link**:
A Link from a firm to a listed firm in which it holds an equity stake.

**Market node**:
A market for an input or an end product, identified by a 6-digit Harmonized System code for goods or a BEA detail commodity code for services, each rolling up to a BEA parent.
_Avoid_: Category, sector node, industry node

**Supplier**:
The providing firm in a Supply link.
_Avoid_: Vendor, upstream firm

**Customer**:
The receiving firm in a Supply link.
_Avoid_: Client, buyer, downstream firm

**Competitor**:
Either firm in a Competition link.
_Avoid_: Rival, peer

**Dependency**:
How much one side of a Link relies on the other, measured separately for each side.
_Avoid_: Weight, strength

**Input specificity**:
How customized and hard to replace the goods or services flowing through a Supply link are.

**Link record**:
One relationship extracted from one passage of one filing; Links are aggregated from Link records across filings and both firms.
_Avoid_: Triple, extraction, edge record

**Validity period**:
The dates between which a Link is supported by filing evidence.

**Unnamed dependency**:
A disclosed reliance on a counterparty whose identity cannot be established; it is a firm attribute, not a Link.
_Avoid_: Anonymous customer, latent edge

**Inferred link**:
A Link whose counterparty identity comes from the language model's background knowledge rather than filing evidence, permitted only for Events after the Training cutoff.
_Avoid_: Latent link, predicted edge

### Propagation

**Source**:
The firm whose disclosure creates an event.
_Avoid_: Announcer, origin firm

**Target**:
A firm linked to a Source whose response to the Source's event is measured.
_Avoid_: Neighbor, peer, affected firm

**Propagation**:
The process by which a Source's event reaches its Targets, measured as Transfer and Drift.
_Avoid_: Spillover, contagion, diffusion, transmission

**Transfer**:
A Target's abnormal return during the Source's announcement window.
_Avoid_: Spillover, information transfer, transmitted move

**Drift**:
A Target's abnormal return after the Source's announcement window has closed.
_Avoid_: Momentum, delayed reaction, post-event drift

**Path pattern**:
A typed two-hop route by which an Event can reach a Target, such as an upstream chain or a horizontal route through a shared Customer.
_Avoid_: Indirect link, second-order edge

**Control pair**:
A Source Event paired with an unlinked, size-matched firm from the Target's industry, used to separate Link-specific Propagation from industry-wide movement.
_Avoid_: Placebo target, matched peer

**Pseudo-Event**:
A randomly chosen non-Event day for a Source, used to confirm that measured Transfer depends on an actual disclosure.
_Avoid_: Fake event, placebo date

**Rewired placebo**:
A copy of the network with Links randomly reassigned while every firm keeps its number of Links, used to show that results come from real Links rather than network shape.

### Prediction

**Prediction moment**:
A point in an Event's timeline defined by the information available at that point: Pre-event, Release, Early reaction or Post-reaction.
_Avoid_: Stage, phase, horizon

**Pre-event**:
The Prediction moment before the disclosure, available only for scheduled Earnings Events.

**Release**:
The Prediction moment when the disclosure is public but no price reaction has been observed.

**Early reaction**:
The Prediction moment after the Source's first minutes of trading following the disclosure have been observed.

**Post-reaction**:
The Prediction moment after Day 0 has closed.

### Measurement

**Announcement window**:
The period over which an Event's immediate reaction is measured: Day 0 at daily resolution, or a Narrow window at intraday resolution.
_Avoid_: Event window

**Narrow window**:
An intraday Announcement window running from just before the disclosure's timestamp to one hour after it, within the trading session the disclosure lands in.
_Avoid_: Intraday window, high-frequency window

**Priced window**:
A Narrow window in which a stock has fresh, sufficiently tight quotes at both ends; otherwise the daily window is used.

**Early reaction window**:
The Source's first half hour of trading after the disclosure, which forms the information added at the Early reaction moment.

**Drift horizon**:
The number of trading days after Day 0 over which Drift is accumulated.
_Avoid_: Holding period

### Impact

**Expected impact**:
The signed median forecast of an outcome, positive or negative.
_Avoid_: Prediction, signal, target price, opportunity

**Impact range**:
A calibrated two-sided interval for an outcome at a stated coverage level, 80% by default and 95% as the stress range.
_Avoid_: Risk range, confidence interval, expected move, band

**Calibration group**:
A subset of forecasts calibrated separately so that coverage holds within it: market regime, Event class, size tercile and Target role.
_Avoid_: Bucket, segment

**Hidden exposure**:
The part of a portfolio's Expected impact that arrives through firms the portfolio does not hold, favorable or unfavorable.
_Avoid_: Indirect risk, second-order exposure

**Network event calendar**:
The aggregation of Pre-event forecasts over the scheduled Earnings Events of linked Sources in the coming trading week.
_Avoid_: Earnings calendar, risk calendar

**Scenario**:
A hypothetical Shock card fed to the predictive models to explore how a disclosure that has not happened would propagate; its outputs are outside the evaluated distribution and are labeled as such.
_Avoid_: Simulation, what-if prediction

**Track record**:
The realized coverage of past forecasts from the same Calibration group, shown alongside each forecast.
_Avoid_: Accuracy, hit rate

### Data

**Valid time**:
When a fact is true in the world, such as a Link's Validity period or the fiscal quarter of Reported figures.
_Avoid_: Effective date, period

**Knowledge time**:
When a fact became knowable, such as a filing's acceptance timestamp; every as-of query filters on it.
_Avoid_: Load time, ingestion time, publication date

**Run manifest**:
The record behind a result: code commit, DuckLake snapshot, configuration, Research model weight hashes and prompt versions.
_Avoid_: Run log, metadata

**Prospective forecast log**:
The append-only record of every live forecast, written with its timestamp before its outcome exists and hashed daily into git.
_Avoid_: Prediction history, forecast cache

### Evaluation

**Explanatory track**:
The regression models that test the Sign matrix and the nested content comparisons with interpretable coefficients.
_Avoid_: Inference model, econometric model

**Predictive track**:
The quantile models that produce forecasts at each Prediction moment and are compared against baselines on out-of-sample loss.
_Avoid_: ML model, forecasting model

**Training cutoff**:
The latest training-data date among all language models whose outputs feed features or results.
_Avoid_: Knowledge cutoff, model date

**Research model**:
A language model whose outputs feed research results; it must have fixed weights and a training cutoff that is documented or bounded by its release date.
_Avoid_: Production model, the LLM

**Walk-forward evaluation**:
Out-of-sample prediction of each year by models trained only on Events from earlier years.
_Avoid_: Backtest, cross-validation

**Pre-registration**:
The record of hypotheses, the Sign matrix, metrics and decision rules, frozen by a tagged commit before outcomes are joined to Events.
_Avoid_: Analysis plan, protocol

**Final holdout**:
The Events after the Training cutoff plus a safety margin, evaluated exactly once with frozen models.
_Avoid_: Test set, out-of-sample period

**Lookahead**:
Knowledge of what happened after a Prediction moment leaking into a model's inputs or into a language model's judgments.
_Avoid_: Leakage, future bias

**Verified quote**:
A verbatim passage that a Link or Shock statement cites and that is confirmed to exist in its source document.
_Avoid_: Citation, evidence snippet

**Masking**:
Replacing the Source's name, ticker and brand names with placeholders before its disclosure is typed.
_Avoid_: Anonymization, redaction

**Gold set**:
The reference labels against which every extraction and typing accuracy is measured, built from Labeling panel output with human adjudication and a random audit.
_Avoid_: Ground truth, test data

**Labeling panel**:
Two models from different families, excluding the quality reference, that label Gold set items independently.
_Avoid_: Annotators, judges

**Consensus audit**:
A random sample of items the Labeling panel agreed on, checked by a human to estimate how often the panel is jointly wrong.
