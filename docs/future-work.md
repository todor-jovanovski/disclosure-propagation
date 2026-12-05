# Future work

Status: living document.
These parts of the design were deferred by [ADR-0022](adr/0022-lean-scope.md) because their compute, paid data or analysis load outweighed their value for the first complete version.
Each entry says what restoring it adds, what it takes, and where it plugs into the architecture through the extension points in [spec section 14.1](spec.md#141-extension-points).
The full design they come from is archived in [archive/full-design-spec.md](archive/full-design-spec.md), and the ADRs as they stood for it are in git history at commit `868e140`.
Within each group, entries are ordered by their value to the thesis.

## Research design

### Intraday Narrow windows and the Early reaction moment

- Adds: isolation of each Event from same-day news and from linked firms' same-day Events, the two largest identification threats of daily windows; the Early reaction moment, which tests whether content matters once the Source's first minutes of trading are known; live updates 30 minutes after a release.
- Takes: onset detection, Priced-window rules with a spread cap, quote fetching per window from Alpaca's free consolidated feed (2016 onward), outcomes for remaining Transfer, and the deferred hypothesis that content beats the early price reaction.
- Extension point: a new window kind in the outcomes table; Early reaction slots between Release and Post-reaction in the Prediction moment enumeration.
- Design: archived spec 4.2-4.4 and 21; the earlier version of ADR-0004.

### Path patterns and the depth ablation

- Adds: two-hop Propagation (upstream and downstream chains, horizontal routes through a shared Customer or Supplier) with pre-registered signs, and the depth at which real Links stop beating Rewired placebos, measured with a relational graph network over one to four hops.
- Takes: path enumeration with damping, the two-hop Sign matrix derivation, a graph model trained per walk-forward fold, and a two-hop timing test that also needs intraday windows.
- Extension point: new steps over the dated Links table; the graph model joins the Predictive track's model registry.
- Design: archived spec 5.9, 7.1 and 11.3; [ADR-0008](adr/0008-propagation-depth.md), kept as superseded.

### Exposure links and Market nodes

- Adds: Propagation of shocks about shared inputs and end markets that firm-to-firm Links miss (the messenger route), and a Hidden exposure view by market, such as memory chips or freight.
- Takes: a hierarchical classifier from text to 6-digit Harmonized System codes and BEA commodity codes, the Pierce and Schott (2012) concordance, Market node accuracy on the Gold set, and Exposure columns in the Sign matrix.
- Extension point: a new Link type and node kind in the Links table; Market node mentions added to the extraction task.
- Design: archived spec 3.4, 5.1, 5.6 and 7; the earlier version of ADR-0005.

### Ownership links

- Adds: a control for mechanical pass-through between listed firms and stake-based exposure in the app.
- Takes: parsing 13F, 13D and 13G holdings, mapping CUSIPs to CIKs, and equity-method notes.
- Extension point: a new Link type with its own ingestion step.
- Design: archived spec 5.1 and 5.2.

### Identification of unnamed counterparties and Inferred links

- Adds: Links behind "Customer A, 17% of revenue", which filers withhold precisely when the relationship matters most, and, after the Training cutoff, a lookahead-free test of whether a language model's background knowledge recovers hidden relationships.
- Takes: an evidence cascade over the firm's earlier filings, the counterparty's filings, XBRL concentration members and agreement exhibits; then, for holdout Events only, an identification task with a confidence score.
- Extension point: Unnamed dependencies are already stored with their shares; identification is a new language-model task that turns them into Links.
- Design: archived spec 5.5; the earlier version of [ADR-0010](adr/0010-unnamed-counterparties.md).

### Materiality classification of all candidate items

- Adds: Material Events from material agreements and their terminations (1.01, 1.02), Regulation FD and other news (7.01, 8.01) and foreign issuers' 6-K material events, which populate the Corporate control and Regulation rows of the Sign matrix and the hypothesis that material Events move Sources more than routine ones.
- Takes: a materiality classifier over many times more filings, a 500-item Gold set component, and several times the language-model compute.
- Extension point: Event classes are configuration over forms and items; the classifier is a new task.
- Design: archived spec 4.1 and 6.6.

### Link updates between annual reports

- Adds: timelier Links from 10-Q concentration notes, 8-K agreement items (1.01 starts, 1.02 terminations) and Exhibit 10 contracts with signing dates.
- Takes: extraction over 10-Qs and agreements, roughly tripling the extraction corpus.
- Extension point: new document types for the existing extraction task.
- Design: archived spec 5.2 and 5.7.

### Further lookahead controls

- Adds: replication of Channel and Quantity direction labels with chronologically consistent ChronoBERT encoders (He et al. 2026), and a lookahead-propensity covariate from recall queries (Gao, Jiang and Yan 2025).
- Takes: an encoder fine-tuned per sample year on labels without outcome knowledge, and a pass of recall queries per Source and quarter.
- Extension point: a new language-model task and a new representation in the Explanatory track.
- Design: archived spec 8 and 10; the earlier version of [ADR-0009](adr/0009-lookahead-controls.md).

### Partial pooling across Channels

- Adds: a hierarchical model reporting the whole Sign matrix with shrinkage, which helps sparse cells.
- Takes: a Bayesian or mixed-effects estimation step alongside the panel regressions.
- Extension point: a new step in the Explanatory track.
- Design: archived spec 10.

### Raw text embeddings as a content representation

- Adds: a stronger non-theoretical comparison for the taxonomy in the Predictive track.
- Takes: an embedding model with a cutoff no later than August 2024 and one more ablation.
- Extension point: a new content representation input to the model registry.

### Further baseline networks

- Adds: input-output links between industries (Menzly and Ozbas 2010), EDGAR co-search peers (Lee, Ma and Wang 2015) and 13F co-ownership peers (Anton and Polk 2014), so RQ1 compares against the full set of established networks.
- Takes: BEA input-output tables with an industry mapping, terabytes of EDGAR log files (2003-2017 and 2020-2025), and 13F parsing shared with Ownership links.
- Extension point: new steps producing baseline-network tables in the existing shape.
- Design: archived spec 5.8.

## Models and labels

### Verifier model

- Adds: a second model from another family that independently checks each extracted Link record and re-types Channel and Quantity direction, with agreement as a confidence score.
- Takes: roughly double the language-model compute.
- Extension point: a new language-model task; confidence becomes a Link attribute and a feature.

### Labeling panel and frontier quality reference

- Adds: Gold set labels from two frontier models of other families with adjudication of their disagreements, and a measured gap between the Research model and the frontier, capped by a decision rule.
- Takes: paid API access, estimated at $300-1,600 for the panel and $100-210 for the reference in December 2026.
- Extension point: pre-fill sources are interchangeable in the labeling tool.
- Design: archived spec 8 and 9.1; the earlier versions of ADR-0011 and ADR-0012.

### Live side-by-side frontier comparison

- Adds: evidence on whether fresher model knowledge improves live forecasts, without Lookahead because live Events are prospective.
- Takes: a frontier model with a recent cutoff on a sample of live Events, within free-tier quotas or a small budget.
- Extension point: a second Research model configuration in the live pipeline, logged separately in the Prospective forecast log.

## Data

### Sharadar Prices

- Adds: survivorship-complete daily prices with a securities master mapping tickers to CIKs, closing the gap before mandatory cover-page tagging; full history ($39 per month) also restores Events from 2005 and the 2008 crisis.
- Takes: a subscription and a provider implementation.
- Extension point: the price provider interface.
- Design: [ADR-0003](adr/0003-data-sources.md).

### Market benchmarks in research

- Adds: option-implied moves as the market's own forecast to benchmark Pre-event Source-reaction ranges against, and consensus-based surprises next to the time-series SUE.
- Takes: Alpaca's indicative option history covers only February 2024 onward, which spans the Final holdout, and historical consensus estimates are not free.
- Extension point: Context feeds already ingest both live; storing their history makes them benchmarks.

### External entity identifiers

- Adds: LEIs and Wikidata identifiers with dated parent relationships and aliases, improving entity resolution for brands and private firms.
- Takes: GLEIF and Wikidata ingestion and dated parent logic.
- Extension point: aliases feed the existing candidate generation in entity resolution.

## Product

### Web app and Scenario explorer

- Adds: a network explorer with an as-of slider and path finder, an Event explorer, portfolio analytics, a methodology page, a browser-based adjudication queue, and the Scenario explorer for hypothetical Shock cards.
- Takes: a Vite and React app on the shared TypeScript package.
- Extension point: `packages/shared/` and the versioned API.
- Design: archived spec 16.2.

### ETF look-through

- Adds: spillovers and Hidden exposure for ETF holdings through their constituents.
- Takes: daily holdings files published by ETF issuers.
- Extension point: holdings are expanded into constituents before portfolio aggregation.

### Macro release calendar

- Adds: FOMC decisions and CPI and jobs releases in the calendar, with the portfolio's historical range on such days.
- Takes: release dates from FRED's release calendar and a Baseline range conditioned on release days.
- Extension point: the Network event calendar accepts market-wide calendar items.

### Public release

- Takes: commercial or display licenses for every data source shown to other users, and a legal review of investment-adviser rules ([ADR-0018](adr/0018-personal-deployment.md)).

## Infrastructure

### DuckLake, Dagster and MLflow

- Adds: table snapshots and time travel, an orchestration UI with lineage and sensors, and experiment tracking.
- Takes: replacing the Parquet layout behind the table interface, wrapping steps as assets, and logging runs to a tracking server.
- Extension point: the table interface and plain step functions ([ADR-0016](adr/0016-data-storage.md), [ADR-0017](adr/0017-pipeline-and-reproducibility.md)).

### Third-party pre-registration

- Adds: an embargoed registration on the Open Science Framework as an independent timestamp next to the git tag.
- Takes: publishing under the author's name, which is the author's decision ([ADR-0015](adr/0015-preregistration.md)).
