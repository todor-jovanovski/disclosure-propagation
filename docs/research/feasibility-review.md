# Feasibility and scope review

Scope was decided without weighing data costs.
This review fits it to the author's budget, one item at a time, and records each outcome here.
Status: in progress.

## Constraints

- Recurring spending is at most about $30 per month.
- Servers and GPUs are available in-house, so compute and hosting are not rented.
- Android and iOS developer accounts already exist.
- Only what the budget or the available data makes impossible is cut; development effort and deadlines carry no weight.
- Prices were rechecked on vendor pages on 1 December 2026 and must be rechecked again before buying.

## Decisions

| Item | Decision | Recurring cost | What it costs the research |
|---|---|---|---|
| Daily prices and reference data | Sharadar Prices with 10 years of history; fundamentals, market capitalization and holdings rebuilt from SEC XBRL, cover-page share counts and Form 13F data sets ([ADR-0003](../adr/0003-data-sources.md)) | $19/month | The sample starts with 2016 filings and 2018 Events: the 2008 crisis is lost, 2020 appears only in training, walk-forward evaluation starts in 2021, and the Final holdout is unchanged ([ADR-0007](../adr/0007-evaluation-splits.md)) |
| Intraday prices | Alpaca Basic: consolidated quotes, trades and minute bars from 2016, with the latest 15 minutes withheld | $0 | Some delisted stocks lack intraday history and use daily windows; live Early reaction outputs target 30 minutes instead of 15 |
| iOS and Android installation | Existing developer accounts | $0 | None |

The upgrade path is Sharadar Prices with full history ($39 per month or $299 per year), which restores Events from 2005 and walk-forward evaluation from 2008, with intraday data still from 2016.

### Impossible within the constraints

| Original scope | Why | Outcome |
|---|---|---|
| Intraday data before 2016 | Only Massive Stocks Advanced has quotes from 2003, at $199/month | No effect while the sample starts in 2016 |
| Daily prices before December 2016 | Full history costs $39/month; no free survivorship-free source exists | The sample starts in 2016 |
| Real-time consolidated live prices | Alpaca's real-time consolidated feed costs $99/month | Live intraday prices are delayed by 15 minutes |

## Open items

| Item | Scope assumption | Price if bought | Candidate within the constraints |
|---|---|---|---|
| Research model inference for full-corpus runs | Self-hosted gpt-oss-120b plus a verifier on 80 GB GPUs ([ADR-0011](../adr/0011-research-models.md)) | Estimated 1,300-4,500 H100-hours at $1.73-2.84/hour | In-house GPUs |
| Live Research model inference | Serverless H100 GPUs scaling to zero ([ADR-0019](../adr/0019-live-pipeline.md)) | Estimated $250-900/month at Modal's $3.95/hour | In-house GPUs |
| Main server | One dedicated server with 128 GB RAM and several TB of NVMe ([ADR-0021](../adr/0021-deployment.md)) | Hetzner AX102: €259/month plus €129 setup | In-house server |
| Raw data backup | Object storage without egress fees | R2 $15/TB-month, B2 $6.95/TB-month, Hetzner Storage Box 1 TB €3.20/month | In-house storage or a Storage Box |
| Upcoming earnings dates | An earnings-calendar API | Free tiers to about $99/month | A free tier |
| Labeling panel | Two frontier models from non-Anthropic families on the Gold set ([ADR-0012](../adr/0012-gold-set.md)) | Estimated $300-1,600 (GPT-6.2 Astra $8/$40, Gemini 4 Argon $4/$20 per million input/output tokens) | Free-tier and open-weights models from other families |
| Quality reference | Claude Opus 5.5 on the Gold set test split | Estimated $100-210 ($4/$20 per million tokens; batch halves it) | The author's Claude subscription, or no reference |
| Live side-by-side frontier comparison | A frontier model on live Events | Estimated $100-200/month | A free-tier model with a recent training cutoff, on a quota-limited sample |

The inference estimates assume the full original corpus (about 130,000 annual reports, 340,000 10-Qs, 430,000 Earnings Events and 760,000 Material Event candidates from 2003 to 2026), about 20-45 billion tokens through gpt-oss-120b and 8-28 billion through the verifier, about 9,000 tokens per second per H100 for gpt-oss-120b (SemiAnalysis InferenceX), a 30% slowdown for batch-invariant mode, and 30-50% for reruns.
The 2016 sample start shrinks the corpus to roughly 55,000 annual reports and 160,000 Earnings Events, and the development sample will refine the token counts.

## Scope trim candidates

None of these is impossible within the constraints, so all stay in scope except where an open item above decides otherwise.

| Addition | Decided in | What trimming it would cost |
|---|---|---|
| Material Events | [ADR-0002](../adr/0002-event-scope.md) | Loses bankruptcies and restatements, the negative-control event classes and the cross-class generalization test |
| Foreign private issuers (Form 6-K) | [ADR-0002](../adr/0002-event-scope.md) | Foreign supply-chain hubs never act as Sources |
| Narrow windows and the Early reaction moment | [ADR-0002](../adr/0002-event-scope.md), [ADR-0004](../adr/0004-nested-prediction-moments.md) | Kept with Alpaca's free consolidated feed |
| Exposure links and Market nodes | [ADR-0005](../adr/0005-link-types.md) | Shocks about shared inputs and end markets cannot propagate beyond firm-to-firm links |
| Ownership links | [ADR-0005](../adr/0005-link-types.md) | No control for mechanical pass-through; product loses stake-based exposure |
| Live side-by-side frontier comparison | [ADR-0011](../adr/0011-research-models.md) | No evidence on whether fresher model knowledge improves live predictions; see open items |
| Scenario explorer on the web | Grilling, product screens | Loses hypothetical exploration of Propagation; its outputs are unevaluated by construction |

## Author actions and gates

These are decisions and actions for the author.

Before using in-house hardware:

- Written permission from the employer to run the project on its servers and GPUs, including who owns work done on them.
- Sharadar and Alpaca licenses are personal and forbid use by or within an organization, so their data stays in the author's own storage on those machines and is used only by the author.

Before any public release (see [ADR-0018](../adr/0018-personal-deployment.md)):

- Commercial or display licenses for every data source shown to other users.
- A legal review of whether portfolio-specific risk analysis for other users falls under investment-adviser rules.
- Written confirmation from the data vendors if examiners are to use the app hands-on.
