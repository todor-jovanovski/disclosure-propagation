# Scope research: events, company networks and risk

Status: research input for the spec grilling sessions, not a decision record.
The lean scope ([ADR-0022](../adr/0022-lean-scope.md)) later deferred several parts of the design discussed here; see [future-work.md](../future-work.md).
Literature search date: November 2026.
Canonical terms live in [CONTEXT.md](../../CONTEXT.md) and decisions in [docs/adr](../adr); both supersede this document where they differ.

## 1. Question

The thesis direction combines three ideas:

- **A. Event-driven analysis:** what a corporate disclosure means for the stock that issued it.
- **B. Risk with honest uncertainty:** calibrated ranges instead of point forecasts.
- **C. The market as a graph:** how a shock spreads through a company network built from filing text.

This document answers whether these combine into one coherent thesis or into clutter.
It also covers what to keep, what to cut and what the end-to-end flow looks like.

## 2. Verdict

The three ideas combine well, on one condition: they must be stages of a single causal story, not three parallel studies.

> A disclosure carries a typed shock.
> The shock reaches other firms through typed, directed economic links.
> The system reports the consequences as calibrated ranges.

Each idea is load-bearing in that story:

- Without A, the graph can only propagate returns or generic sentiment, which existing work already does.
- Without C, A reduces to "an LLM reads an earnings release", a crowded topic with serious lookahead problems.
- Without B, the outputs are point forecasts of very noisy quantities.
  The thesis would then depend on finding tradable alpha, which recent evidence suggests does not survive transaction costs.

Several sub-ideas from the original three do not blend and are cut or demoted (section 5).

## 3. Literature map

### 3.1 Economic links and return predictability

- Cohen and Frazzini (2008) show customer returns predict supplier returns because investors are slow to process news about linked firms.
- Menzly and Ozbas (2010) find the same cross-predictability along input-output links between industries.
- Pandit, Wasley and Zach (2011) study what determines suppliers' price reactions to their customers' earnings announcements.
- Madsen (2017) finds attention to disclosed customers rises before a supplier's own earnings announcement.
  Customer returns predict supplier returns shortly before that announcement, but not after it.
- Ali and Hirshleifer (2020) show that links through shared analyst coverage subsume industry, customer, geographic and technology momentum spillovers.
  This is the strongest threat to any "our network predicts returns" claim.

### 3.2 Information transfer at earnings announcements

- Foster (1981) established that one firm's earnings release moves its industry peers.
- Thomas and Zhang (2008) find late announcers' responses to early announcers' news are partly reversed at their own announcement, consistent with overreaction.
- Hann, Kim and Zheng (working paper) and Guttormsen (2026) show the second moment transfers too: peers' option-implied volatility moves with the announcer's.
- Bergsma et al. (2020) confirm return transfer at earnings announcements across six developed markets.

Transfer at announcements is well established at the industry level.
What is open is whether specific, typed firm-to-firm links carry transfer beyond the industry-wide component.

### 3.3 Shock propagation in production networks

- Lang and Stulz (1992) separate contagion (peers fall) from competitive effects (rivals gain) around bankruptcy announcements.
- Hertzel, Li, Officer and Rodgers (2008) trace the wealth effects of financial distress along the supply chain.
- Barrot and Sauvagnat (2016) show natural-disaster shocks to suppliers propagate to their customers and onward to those customers' other suppliers, beyond one hop.
- Inoue and Todo (2024, revised 2026) find FinBERT news sentiment associates with suppliers' and clients' stock prices before and after disclosure.
  They measure sentiment only, not the channel of the shock.

### 3.4 Company networks from text

- Hoberg and Phillips (2016) build product-similarity networks (TNIC) from 10-K product descriptions.
  These capture relatedness, without direction or type.
- Lee, Ma and Wang (2015) build peer networks from EDGAR co-search logs.
  The logs are free and cover 2003-2017 and 2020-2025, with a gap in between.
- Chung and Tanaka-Ishii (2023) derive links from document embeddings to model momentum spillover.
- Zhou et al. (2025) prompt an LLM with no documents to produce an S&P 500 relationship graph.
  The graph comes from parametric knowledge, is static and is only valid after the model's training cutoff.
- "LLM Latent Edge Measurement" (arXiv 2607.15640, 2026) is the closest work on the graph itself: typed, directed edges with verbatim evidence and multi-agent fusion.
  It covers one snapshot of 42 firms and makes no return claims.
  It notes that its knowledge-agent channel cannot be used for historical analysis without lookahead.

### 3.5 Typed event propagation

- Zhang (arXiv 2607.10932, 2026) proposes LLM-extracted event tuples (demand, capex, pricing, inventory, supply constraint, guidance, regulatory, management) propagating over typed edges.
  The evaluation is simulation only.
  The tested model gates propagation by community membership, and lists shock type interacting with edge type as untested future work.
  In the calibrated simulation, no variant survives 5-10 bps transaction costs as a standalone strategy.

### 3.6 LLMs, text and lookahead bias

- Lopez-Lira and Tang (2023) report that ChatGPT headline sentiment predicts returns.
- Glasserman and Lin (2023) and Sarkar and Vafa (2024) show such results can be contaminated by the model knowing what happened later.
- Gao, Jiang and Yan (2025) propose a statistic to detect lookahead in LLM forecasts.
- He, Lv, Manela and Wu (2026) release chronologically consistent models (ChronoBERT, ChronoGPT) trained only on text available at each date.

### 3.7 Graph neural networks for stocks

- Feng et al. (2019) and Kim et al. (2019, HATS) report gains from relational models.
- Monte (2026) finds GCN and GAT models on correlation graphs underperform ridge regression, and a random graph beats the real one at larger neighborhood sizes.
  The study's conclusion: a graph built from similarity is not necessarily a graph of predictive influence.
- Niu et al. (2024) argue graphs should be validated on whether they explain financial phenomena before any GNN is built on them.

### 3.8 Calibrated uncertainty

- Romano, Patterson and Candès (2019) introduce conformalized quantile regression (CQR).
- Gibbs and Candès (2021, 2024) introduce adaptive conformal inference (ACI), which keeps coverage under distribution shift.

### 3.9 The gap

As far as this search found, no study tests on real data whether the content of a disclosure determines how its shock propagates along typed, directed, point-in-time links extracted from filings.
None reports such consequences as calibrated risk either.
The pieces exist separately: graph measurement (3.4), industry-level transfer (3.2), typed propagation in simulation (3.5) and conformal methods (3.8).
Joining them on real data is the contribution.

## 4. Pairwise blend analysis

### A × C: strong

The text says which channel a shock travels through, and the graph says where that channel leads.

- A customer missing on weak end demand should hurt its suppliers (same sign along supplier links).
- A customer missing on a one-off litigation charge should barely propagate.
- A firm reporting a supply constraint may benefit its competitors (opposite sign along competitor links).

Propagation driven by the source firm's return alone cannot tell these cases apart, which is where the novelty lies.
Both sides use the same corpus (EDGAR) and the same grounded extraction machinery.
The risk is sparsity: shock types × link types × directions create many cells.
A coarse taxonomy and pooled or hierarchical models mitigate it.

### C × B: strong

Framing propagation as risk rather than alpha protects the thesis against its most likely negative result.

- Transfer on the announcement day is prices correctly updating, not a mispricing, so it does not disappear when exploited.
- Post-event drift along links is a mispricing that may have decayed or been subsumed (Ali and Hirshleifer 2020; Zhang 2026 after costs).

A risk statement such as "on Customer Y's announcement day, your holding X carries an expected move of ±Z%" is useful and testable whether or not drift exists.
The documented implied-volatility transfer (3.2) supports a second-moment version: a network-borne event calendar.

### A × B: moderate

The pre-event expected move for a firm's own earnings is the weakest research piece.
The market's own estimate, the options-implied move, is not in the data, so the most relevant benchmark is unavailable.
It stays as a product feature and as the source node of the cascade, with calibration quality as its research claim rather than accuracy against the market.

## 5. What does not blend

| Sub-idea | Origin | Decision | Reason |
|---|---|---|---|
| LLM predicts the issuer's own return from the release | A | Demote to validating the shock typing | Crowded, lookahead-prone, and end-of-day data only sees the reaction after the market moved |
| Time-series foundation models vs GARCH for daily volatility | B | Cut | Different data and a different question, effectively a second thesis |
| Standalone regime model (e.g. a hidden Markov model) | B | Cut; regime enters only as a conditioning variable for calibration | Adds a model without adding to the story |
| GNN as a goal in itself | C | Demote to a candidate model for multi-hop propagation | Must beat edge-level baselines and survive rewired-graph placebos (3.7) |
| Community detection | C | Cut | Not needed for the causal story |
| Monthly momentum-spillover portfolios | C | Demote to an economic-significance check | The alpha framing is fragile after costs (3.5) |
| Edges from the LLM's parametric knowledge | C | Cut from historical research | Lookahead by construction |
| Earnings call transcripts, news and social media | A | Cut | Licensing; the 8-K press release carries the core content |
| Multi-agent LLM analyst | D | Cut | Crowded and hard to evaluate |

Anti-clutter rule for the whole project: every product screen traces to a research output, and every research output has a place in the product.

## 6. Draft research questions

**RQ1 (measurement).**
Can filings-only, evidence-grounded LLM extraction build an accurate, point-in-time, typed and directed company network at universe scale?
What does it capture that industry codes, return correlations, TNIC and co-search networks miss?

**RQ2 (shock content).**
Can an LLM classify the shock in an earnings disclosure by channel, direction and scope?
Does that classification explain the announcer's own reaction beyond the earnings surprise?

**RQ3 (propagation, core).**
Do announcement shocks transmit to linked firms beyond industry-wide co-movement?
Are the sign and magnitude governed by shock type × link type × dependency strength?
Announcement-day transfer and post-event drift are tested separately, and transfer beyond one hop is an extension.

**RQ4 (risk).**
Can direct and transmitted effects be forecast as intervals that stay calibrated across market regimes?
Can they be aggregated into portfolio exposure, including exposure through firms the user does not hold?

RQ3 is the headline.
RQ1 is its instrument, RQ2 its input and RQ4 its deliverable form.

## 7. Identification and evaluation threats

| Threat | Handling |
|---|---|
| Common shocks mistaken for transmission | Industry-by-date fixed effects or industry-matched benchmarks; placebo with same-industry unlinked firms; degree-preserving rewired graphs |
| Earnings-season clustering, where linked firms announce in the same week | Flag or exclude targets with their own announcement in the window; distinguish first and later announcers |
| Day-0 misalignment | The EDGAR acceptance timestamp decides pre-open, intraday or post-close |
| Analyst co-coverage subsuming link effects | No I/B/E/S access; co-search and 13F co-ownership networks serve as proxies, and the limitation is stated |
| LLM lookahead | Filings-only extraction; verbatim quote verification; entity masking for shock typing; post-cutoff holdout; optional robustness check with chronologically consistent models |
| Latent counterparties such as "Customer A, 17% of revenue" | Resolving them from model knowledge is lookahead before the Training cutoff; see [ADR-0010](../adr/0010-unnamed-counterparties.md) |
| Survivorship | Sharadar includes delisted firms; superseded by free data, where delisted firms come from a ticker map whose coverage is measured (see [ADR-0003](../adr/0003-data-sources.md)) |
| Multiple testing across many cells | Hypotheses fixed in the spec before testing; Harvey, Liu and Zhu (2016) thresholds or false discovery rate control |
| Graph credit inflated by a flexible model | Validate the graph directly (RQ1) before modeling; rewired-graph placebo |

## 8. End-to-end flow

```
Sources
  SEC EDGAR: 10-K, 10-Q, 8-K, XBRL, co-search logs
  Sharadar: prices, historical universe, fundamentals, 13F holdings
  Fama-French factors, FRED, TNIC
      |
1. Point-in-time foundation
  entity master (CIK, permaticker), universe as of each date, filing acceptance timestamps
      |
2. Company network [RQ1]
  candidate passages -> grounded LLM extraction -> quote verification
  -> entity resolution -> typed, directed edges with validity intervals
      |
3. Event layer [RQ2]
  earnings calendar (8-K Item 2.02) -> day-0 alignment
  -> earnings surprise and own abnormal return -> shock card (type, direction, scope, quotes)
      |
4. Propagation [RQ3]
  event studies along edges vs baseline networks -> edge-level models -> multi-hop model if justified
      |
5. Risk [RQ4]
  calibrated intervals (CQR + ACI) for direct and transmitted moves -> portfolio exposure
      |
6. Serving
  API -> mobile app, web app
```

### Walkthrough

You hold Supplier X.
Customer Y, which X's 10-K names as 22% of its revenue, reports on Thursday after the close.

1. Before the event, the watchlist shows Y's expected move and X's network-borne expected move on Y's announcement day.
2. At the release, Y's shock card reads "end-demand weakness, guidance cut, inventory reduction at component suppliers", each claim backed by a quote.
3. On day 0, Y falls 9% in abnormal terms.
   X shows an expected transmitted range for the next five days, with the edge evidence one tap away.
4. In the portfolio view, X's exposure appears as hidden exposure through Y, which you do not hold.

## 9. Product mapping

| Screen | Research output |
|---|---|
| Mobile watchlist: expected-move band, including network-borne moves | RQ4 |
| Mobile event detail: shock card, "spreads to" list, small 1-hop graph | RQ2, RQ3 |
| Mobile exposure tab: hidden exposure | RQ4 |
| Notifications: event at a watched or linked firm | RQ3 |
| Web graph explorer with time slider and edge evidence | RQ1 |
| Web event deep dive | RQ2, RQ3 |
| Web methodology: backtests and calibration plots | RQ3, RQ4 |

## 10. Data and LLM access

### Free core

- EDGAR provides filings, XBRL financial data, acceptance timestamps and co-search logs.
- Fama-French factors, FRED and TNIC are free.
  TNIC is keyed by Compustat gvkey and not lagged to filing dates, so the method is replicated instead (see [ADR-0003](../adr/0003-data-sources.md)).
- XBRL customer-concentration facts (ConcentrationRiskPercentage1 on the major-customers axis) are a free, structured source for checking customer edges.
  Many of their members are anonymized ("Customer A"), so they only partly name counterparties.
- REFinD (SIGIR 2023) contains no supplier, customer or competitor relations.
  The RQ1 gold set therefore has to be built and human-verified within this project.

### Sharadar

Full history (from 1998) lets the sample start when 8-K Item 2.02 began (August 2004) and include 2008 and 2020.
The regime claims in RQ4 need those periods, which favors the full-history tier over the 10-year tier.
The license is personal use only: no redistribution and no published evaluation of the data's quality.
Superseded: the project uses free data only, so Sharadar is the upgrade path rather than a source, and the sample starts with 2017 Events on Alpaca's free prices (see [ADR-0003](../adr/0003-data-sources.md) and [ADR-0007](../adr/0007-evaluation-splits.md)).

### LLM access

Anthropic's terms describe subscription (OAuth) usage limits as assuming "ordinary, individual usage of Claude Code and the Agent SDK".
Development and tests on a subscription fit that description.
The full-corpus research run covers tens of thousands of filings, which is not ordinary individual usage.
Superseded: research outputs come from open-weights Research models with documented early cutoffs, and Claude is limited to development (see [ADR-0011](../adr/0011-research-models.md)).

Design consequence: a provider-agnostic LLM interface plus a content-addressed cache of every extraction, keyed by model id, prompt version and input hash.
Switching authentication then never changes results.

## 11. Open decisions for the grilling sessions

1. ~~Event scope: earnings only, or earnings plus selected unscheduled 8-K items (material agreements, bankruptcy, cybersecurity incidents) as a generalization test.~~ Resolved in [ADR-0002](../adr/0002-event-scope.md).
2. ~~Shock taxonomy granularity.~~ Resolved in [ADR-0006](../adr/0006-shock-taxonomy.md).
3. ~~Link types and the dependency-strength measure.~~ Resolved in [ADR-0005](../adr/0005-link-types.md).
4. ~~Latent counterparty policy.~~ Resolved in [ADR-0010](../adr/0010-unnamed-counterparties.md).
5. ~~Universe for the graph versus the evaluation universe (liquidity filters).~~ Resolved during grilling; see Universe, Listed firm and External entity in [CONTEXT.md](../../CONTEXT.md).
6. ~~Sample period and Sharadar tier.~~ Resolved in [ADR-0007](../adr/0007-evaluation-splits.md) and [ADR-0003](../adr/0003-data-sources.md).
7. ~~Whether post-event drift is tested, or only announcement-day transfer and risk.~~ Resolved in [ADR-0001](../adr/0001-transfer-and-risk-not-alpha.md).
8. ~~Whether multi-hop propagation is in scope.~~ Resolved in [ADR-0008](../adr/0008-propagation-depth.md).
9. ~~Use of chronologically consistent models as a robustness check.~~ Resolved in [ADR-0009](../adr/0009-lookahead-controls.md).
10. ~~Whether the app stays a personal demo or targets public release, given data licensing.~~ Resolved in [ADR-0018](../adr/0018-personal-deployment.md).
11. ~~Application stack and deployment.~~ Resolved in [ADR-0020](../adr/0020-application-stack.md) and [ADR-0021](../adr/0021-deployment.md).

## References

- Ali, U. and Hirshleifer, D. (2020). Shared analyst coverage: Unifying momentum spillover effects. Journal of Financial Economics 136.
- Barrot, J.-N. and Sauvagnat, J. (2016). Input specificity and the propagation of idiosyncratic shocks in production networks. Quarterly Journal of Economics 131.
- Bergsma, K. et al. (2020). Quarterly earnings announcements and intra-industry information transfer from the Pacific to the Atlantic. International Review of Financial Analysis 70.
- Chung, A. and Tanaka-Ishii, K. (2023). Modeling momentum spillover with economic links discovered from financial documents. ICAIF 2023.
- Cohen, L. and Frazzini, A. (2008). Economic links and predictable returns. Journal of Finance 63(4).
- Feng, F. et al. (2019). Temporal relational ranking for stock prediction. ACM Transactions on Information Systems.
- Foster, G. (1981). Intra-industry information transfers associated with earnings releases. Journal of Accounting and Economics.
- Gao, Z., Jiang, W. and Yan, Y. (2025). Detecting lookahead bias in LLM forecasts. arXiv 2512.23847.
- Gibbs, I. and Candès, E. (2021). Adaptive conformal inference under distribution shift. NeurIPS 2021.
- Gibbs, I. and Candès, E. (2024). Conformal inference for online prediction with arbitrary distribution shifts. JMLR 25.
- Glasserman, P. and Lin, C. (2023). Assessing look-ahead bias in stock return predictions generated by GPT sentiment analysis. arXiv.
- Guttormsen, S. (2026). Cross-firm implied volatility spillovers at earnings announcements. SSRN 6629843.
- Hann, R., Kim, H. and Zheng, Y. (working paper). Intra-industry information transfers: Evidence from changes in implied volatility around earnings announcements.
- Harvey, C., Liu, Y. and Zhu, H. (2016). ... and the cross-section of expected returns. Review of Financial Studies 29.
- He, S., Lv, L., Manela, A. and Wu, J. (2026). Chronologically consistent large language models. Journal of Financial Economics 185.
- Hertzel, M., Li, Z., Officer, M. and Rodgers, K. (2008). Inter-firm linkages and the wealth effects of financial distress along the supply chain. Journal of Financial Economics 87.
- Hoberg, G. and Phillips, G. (2016). Text-based network industries and endogenous product differentiation. Journal of Political Economy 124.
- Inoue, H. and Todo, Y. (2024, revised 2026). Stock price responses to firm-level news in supply chain networks. arXiv 2409.06255.
- Kaur, S. et al. (2023). REFinD: Relation extraction financial dataset. SIGIR 2023.
- Kim, R. et al. (2019). HATS: A hierarchical graph attention network for stock movement prediction. arXiv 1908.07999.
- Lang, L. and Stulz, R. (1992). Contagion and competitive intra-industry effects of bankruptcy announcements. Journal of Financial Economics 32.
- Lee, C., Ma, P. and Wang, C. (2015). Search-based peer firms: Aggregating investor perceptions through internet co-searches. Journal of Financial Economics 116.
- LLM latent edge measurement: Point-in-time economic graphs for quantitative investing from corporate disclosures (2026). arXiv 2607.15640.
- Lopez-Lira, A. and Tang, Y. (2023). Can ChatGPT forecast stock price movements? Return predictability and large language models. SSRN.
- Madsen, J. (2017). Anticipated earnings announcements and the customer-supplier anomaly. Journal of Accounting Research 55.
- Menzly, L. and Ozbas, O. (2010). Market segmentation and cross-predictability of returns. Journal of Finance 65.
- Monte, D. (2026). Trading the network I: Do graph neural networks improve equity return predictions? BSIC.
- Niu, Y. et al. (2024). Evaluating financial relational graphs: Interpretation before prediction. arXiv 2410.07216.
- Pandit, S., Wasley, C. and Zach, T. (2011). Information externalities along the supply chain. Contemporary Accounting Research 28(4).
- Romano, Y., Patterson, E. and Candès, E. (2019). Conformalized quantile regression. NeurIPS 2019.
- Sarkar, S. and Vafa, K. (2024). Lookahead bias in pretrained language models. SSRN 4754678.
- Thomas, J. and Zhang, F. (2008). Overreaction to intra-industry information transfers? Journal of Accounting Research 46(4).
- Zhang, L. (2026). LLM-enhanced dynamic financial knowledge graphs for cross-entity signal propagation and alpha discovery. arXiv 2607.10932.
- Zhou et al. (2025). Zero-shot extraction of stock relationship graphs with LLMs. FinNLP 2025.
