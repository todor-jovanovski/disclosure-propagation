# Does What a Company Discloses Shape How Its Suppliers, Customers and Competitors Are Repriced?

*Company Networks from SEC Filings and Calibrated Risk Forecasts*

Event-driven, uncertainty-aware analysis of how corporate disclosures propagate through company networks built from SEC filings.
Master's thesis in Data Science, delivered as a research pipeline with a cross-platform mobile app on top.
The app also carries three course projects: Smart Mobile Applications, Ambient Intelligence and Applied Machine Learning.
It is research software, not investment advice: its ranges and forecasts are research outputs, and nothing in it recommends buying or selling a security.

## Status

The scope was locked on 5 December 2026: lean scope, free data only, one low-end GPU ([ADR-0022](docs/adr/0022-lean-scope.md)).
Phases 1 (scaffolding) and 2 (the point-in-time foundation) are done: filings, companies, XBRL facts, the trading calendar, Events with Day 0, the ticker history, raw prices with corporate actions confirmed by the price and splits from restated XBRL facts, securities dated by the trades of each symbol, daily total and abnormal returns, SIC history, factors, the Universe with market capitalization, and the survivorship measurement (98% of delisted companies recovered from 2016) are built.
The development sample is chosen (`src/disprop/development_sample.py`).
Phase 3 (network and Shock cards on the development sample) is in progress: the sample's annual reports are fetched, sectioned and filtered into candidate passages, and dated aliases, depositary ratios, Baseline ranges and the baseline networks are built: return-correlation partners, and product-similarity peers each month from 10-K business descriptions (a replication of Hoberg and Phillips' TNIC, checked on the full corpus's 4,847 10-Ks of 2022, which are fetched).
FinBERT, the sentiment baseline, has rated the development corpus's 789 Event disclosures (`uv sync --extra finbert`).
The language-model steps are written and wait for the in-house GPU: Link extraction and entity resolution, the 6-K Earnings Event and CEO or CFO classifications, and the Shock card tasks (brand names for Masking, Reported figures with the Release kind, Shock statements, Novelty and statement counterparties); so are the CPU steps around them: Links with Validity periods, Events merged from classified disclosures, Masking, the XBRL check of Reported figures, the surprise measures (SUE, revenue surprise and guidance change), the Shock card assembly and the quotes read back as filed for the app.
They compute their partitions at once against a batching server, and [docs/gpu-run.md](docs/gpu-run.md) gives the serving, the server check (`disprop model check`), the order of the runs and their estimated cost: hours for the development and gold corpora, two to three weeks of one RTX 3090 for the full corpus by the server's settings.
The analysis that follows the Pre-registration is written and tested on synthetic data from the first join to the reports, and refuses to run on the store before the `preregistration` tag: every hypothesis of the Explanatory track with its placebos and robustness runs (`disprop hypotheses`), and the Predictive track with its ablations, baselines, attributions, portfolio ranges, live forecasts and Prospective forecast log (`disprop forecast`, [ADR-0028](docs/adr/0028-explanatory-specification-and-live-forecasts.md)); [docs/preregistration.md](docs/preregistration.md) is drafted in full for the freeze.
The Predictive track compares LightGBM on the features with LightGBM on the values a pretrained autoencoder compresses them into, as the Applied Machine Learning course asked ([ADR-0027](docs/adr/0027-autoencoder-comparison.md)); once the full corpus has run and the Pre-registration is tagged, `disprop forecast compare` runs it on a CPU ([docs/gpu-run.md](docs/gpu-run.md#after-the-freeze-the-hypotheses-and-the-forecasts)).
Customer concentration facts from SEC's Financial Statement and Notes Data Sets, the external check of Supply links, are fetched for the development sample's years.
The forecasting feature tables that hold no outcome, built alongside phase 6 for the Predictive track (phase 10), are done: company and market regime features by session, each row with its Knowledge time, and the Event, content and pair features steps, which run once Events, Shock cards and Links exist.
Phase 4 (the API and the mobile app) runs on the tables that exist: the app replays any past moment with only what was known then, and the model steps' tables fill its Links, Shock cards and Hidden exposure once their GPU run lands; the Track record shows how the Baseline ranges have held, and both switch to Impact ranges with the Predictive track (phase 10).
Context-aware delivery (the Ambient Intelligence component, phase 9) is built on the device: sensing, Interruptibility rules, the rule and learned delivery policies with their decision log, the Digest and the home-screen widget, from a Baseline Urgency the API gives each update.
The live system's first stage is built ([ADR-0025](docs/adr/0025-live-filings-and-silent-push.md)): a loop reads new filings from EDGAR's Latest Filings feed and daily index after the last bulk file kept, publishes them, wakes the app with silent pushes through Expo, fetches news headlines every half hour and refreshes prices nightly; its services, checks and backup are written for the GPU machine ([deploy](deploy/README.md)), and it waits for that machine and the accounts remote push needs, and the field study for an earnings season.
Headlines come from Alpaca's fiscal.ai news, which starts on 29 April 2026, since Alpaca removed Benzinga's archive; so the news-day robustness run reads each firm's own filings for every Event, and its headlines only from then ([ADR-0026](docs/adr/0026-headlines-and-own-news.md)).
Phase 5 (the Gold set) has begun: its sample is drawn into `gold/` ([ADR-0012](docs/adr/0012-gold-set.md)), its filings form the gold corpus, and the labeling tool, the [annotation guide](docs/annotation-guide.md), the Qwen3 pre-fill steps and the evaluation are built; the labels are the author's to make, and the pre-fill and the Research model comparison wait for the GPU.

## Requirements

- Python 3.12 or later and [uv](https://docs.astral.sh/uv/).
- A contact for SEC's EDGAR, which needs no key: SEC's fair-access policy asks every client to declare a User-Agent with a name and an email, set as `DISPROP_SEC_USER_AGENT`, and the client keeps to its request rate.
- An [Alpaca](https://alpaca.markets) account, where a free paper-trading account's API keys give the daily prices, corporate actions, the asset list and the news headlines the app shows (`DISPROP_ALPACA_KEY_ID`, `DISPROP_ALPACA_SECRET_KEY`).
- For consensus estimates and confirmed earnings dates in the app only: a free key of [Finnhub](https://finnhub.io) or [Alpha Vantage](https://www.alphavantage.co) (`DISPROP_FINNHUB_KEY`, `DISPROP_ALPHA_VANTAGE_KEY`); without one the dates are estimated from each company's history.
- For the FinBERT baseline only: the `finbert` extra (`uv sync --extra finbert`), which adds PyTorch and Transformers and downloads the model from Hugging Face on first use; it runs on a CPU, Apple's GPU or CUDA.
- For the comparison with an autoencoder only: the `autoencoder` extra (`uv sync --extra autoencoder`), which adds PyTorch; it trains on a CPU.
- For the language-model steps only: an OpenAI-compatible server, such as vLLM on a GPU, serving the Research model `openai/gpt-oss-20b` with a context of at least 16,384 tokens (`DISPROP_LLM_*`); every other step runs on a laptop, and [docs/gpu-run.md](docs/gpu-run.md) says how to serve, check and run the models and how long each run takes.
- For the app: Node.js 24.3 or later, pnpm in the version `package.json` names, and Xcode or the Android SDK for a local build, the latter with `ANDROID_HOME` set to it.
- For the app on an iPhone: the paid Apple Developer Program's team in Xcode, or a free Personal Team, whose development build leaves out remote push and Time Sensitive notifications.
  For the latter, set `DISPROP_IOS_FREE_TEAM` to the team's ID for `expo prebuild --platform ios --clean` and the builds after it.
  Make the first build from Xcode, or with `xcodebuild -allowProvisioningUpdates`, which creates the team's profiles, since `expo run:ios` lets Xcode create none for a project that names its team; then trust the developer on the iPhone, in Settings, General, VPN & Device Management.
- For remote push only: an Expo project (`eas init` in `apps/mobile`, with its push credentials from `eas credentials`), the paid Apple Developer Program for iOS, whose builds enable remote notifications, and a Firebase project for Android; without them the app checks for updates when it is opened and when the system runs its background check.
- About 25 GB of disk for the development corpus: SEC's bulk files, the filings and the tables built from them.

`.env.example` lists every setting with its meaning.

## Running the pipeline

```sh
cp .env.example .env   # then fill in the SEC contact and API keys
uv sync
uv run disprop steps                    # list steps in dependency order
uv run disprop run event_filings --upstream  # build a step and everything it needs
uv run pytest                           # tests, including the leakage checks
```

Downloaded and derived data goes to `data/` (git-ignored); each step's output is one Parquet file per partition under `data/tables/`.
SEC's bulk files are daily snapshots, so `--upstream` on a new day downloads them again (about 3 GB, with EDGAR's full index of every quarter since 2015 and the current month of its XBRL feed, against which they are checked; the feed's earlier months, 4.4 GB, are downloaded once) and recomputes the tables built on them, while each filing's partitions stay current unless what they read as known at their acceptance changed; to rebuild only some steps on the current snapshot, run those steps in dependency order without `--upstream`.
A submissions file that EDGAR's index pages contradict where it differs from the XBRL feed or from the last snapshot kept is not kept, and the run stops there, while every step goes on reading the last snapshot kept until a later day's file passes.
Document steps cover the filings that `DISPROP_CORPUS` selects (`development` by default), and the extraction steps need the Research model server set in `.env` (`DISPROP_LLM_*`).

The Gold set has commands of its own:

```sh
uv run disprop gold draw       # draw the units, then, once their documents are fetched, the items
DISPROP_CORPUS=gold uv run disprop run disclosure_screens  # the gold corpus's documents and screens
uv run disprop gold label      # the labeling tool, at http://127.0.0.1:8765
uv run disprop gold status     # labels per component and the time they took
DISPROP_CORPUS=gold uv run disprop run prefill_passages    # the Qwen3 pre-fill (DISPROP_PREFILL_*)
uv run disprop gold evaluate --split development           # measure the Research model's outputs
```

The language-model steps run with one command, and the analysis waits for the Pre-registration tag ([docs/gpu-run.md](docs/gpu-run.md)):

```sh
DISPROP_CORPUS=full uv run disprop model run         # every model step, resuming where it stopped
DISPROP_CORPUS=full uv run disprop hypotheses run    # the Explanatory track's tests and report
DISPROP_CORPUS=full uv run disprop forecast compare  # LightGBM with and without an autoencoder
DISPROP_CORPUS=full uv run disprop forecast ablate   # ablations, baselines and portfolio ranges
```

## Running the API and the app

```sh
pnpm install                 # the TypeScript workspace: apps/mobile and packages/shared
uv run disprop api publish   # the serving database the API reads, from the pipeline's tables
uv run disprop api serve     # the API; needs DISPROP_API_TOKEN in .env
uv run disprop api pair --address http://<address>:8000  # the link that connects the app
uv run disprop live run      # poll EDGAR, publish what is new, wake the app; prices nightly
uv run disprop live status   # the loop's latest poll and push, the devices and open dates
uv run disprop live push     # wake every registered device now
uv run disprop live check    # what the live system should be looked at for
uv run disprop live forecast # forecast new Events, once the product's models are trained
uv run disprop backup <folder>  # copy the store to storage of your own
pnpm --filter @disprop/mobile ios      # or android: a local development build
pnpm generate                # regenerate the client after changing the API
pnpm check                   # types, lint, formatting, tests, generated files current
```

## Repository layout

- `src/disprop/`: the Python package: storage, the step runner and checks (`pipeline.py`, `tables.py`, `raw.py`, `checks.py`), document text, sectioning, the passage filter and entity-resolution candidates (`documents.py`, `sectioning.py`, `passages.py`, `entities.py`, with term lists in `terms/`), the Research model's client and tasks (`llm.py`, `research_model.py`, `extraction.py`, `resolution.py`, `classification.py`, `masking.py`, `figures.py`, `statements.py`, `novelty.py`), surprise measures (`surprises.py`), Links and baselines (`network.py`, `baseline_networks.py`, `baseline_ranges.py`), Fama-French 12 sectors (`sectors.py`), data source clients (`sources/`) and pipeline steps (`steps/`).
- `src/disprop/forecast/`: the Predictive track (Applied Machine Learning): its feature tables (`features.py`, `content.py`, `pair_features.py`, `past_outcomes.py`), the rows and tasks forecast (`rows.py`, `tasks.py`), what each forecaster reads, its representation and its model (`readings.py`, `representations.py`, `autoencoder.py`, `models.py`, `forecasters.py`), walk-forward forecasts with calibrated ranges (`walkforward.py`, `conformal.py`, `forecasts.py`), attributions (`attributions.py`), the comparisons and their reports (`evaluation.py`, `comparison.py`, `report.py`, `ablation_report.py`), portfolio ranges (`portfolio.py`, `portfolio_coverage.py`), and the product's models with the Prospective forecast log (`product.py`, `prospective.py`).
- `src/disprop/hypotheses.py` and beside it: the Explanatory track (`sign_matrix.py`, `intensities.py`, `explanatory.py`, `drift_portfolios.py`, `fundamentals.py`) and RQ1's measures (`network_quality.py`).
- `deploy/`: the live system's services for the GPU machine.
- `src/disprop/gold/`: the Gold set: its draw, the gold corpus, the labels, the labeling tool and the evaluation.
- `gold/`: the drawn Gold set sample and the author's labels, the one exception to keeping data out of git ([ADR-0023](docs/adr/0023-gold-set-in-git.md)).
- `tests/`: unit tests for every module.
- `docs/`: spec, decisions, pre-registration, future work, thesis notes and course documents.
- `src/disprop/api/`: the app's API (FastAPI).
- `src/disprop/live/`: the live loop, which polls EDGAR, publishes and wakes the app with silent pushes (spec 15).
- `apps/mobile/` and `packages/shared/`: the Expo app and the shared TypeScript package with the generated API client (spec section 18, phase 4).

## Documents

- [Spec](docs/spec.md): the thesis and system specification.
- [Decisions](docs/adr): architecture decision records.
- [Glossary](CONTEXT.md): canonical domain terms.
- [Pre-registration](docs/preregistration.md): hypotheses and tests, frozen before outcomes are joined to Events.
- [Future work](docs/future-work.md): deferred parts of the design, each with its extension point.
- [Running the language-model steps](docs/gpu-run.md): serving, the server check, the order of the runs and their cost.
- [Thesis notes](docs/thesis/notes.md): running notes for writing the thesis.
- [Annotation guide](docs/annotation-guide.md): the rules for every Gold set label.
- [Course components](docs/courses): Smart Mobile Applications, Ambient Intelligence, Applied Machine Learning.
- [Feasibility and scope review](docs/research/feasibility-review.md): closed; how each budget item ended.
- [Scope research](docs/research/scope.md): literature map and the reasoning behind the research design.
- [Archived full design](docs/archive/full-design-spec.md): the design before the lean scope.

## License and data

The code and documents are licensed under the [MIT License](LICENSE).
The license covers this repository only, not the data it downloads or the models it calls.
No data is included: every step downloads its data with your own credentials, under each provider's terms.
SEC's EDGAR filings are public, while Alpaca's market data is licensed for personal use, so neither it nor tables derived from it may be shared ([ADR-0003](docs/adr/0003-data-sources.md), [ADR-0018](docs/adr/0018-personal-deployment.md)).
The one exception is the Gold set under `gold/`: the drawn filings' SEC identifiers and the author's labels with quotes from those public filings, which are the author's work and kept in git ([ADR-0023](docs/adr/0023-gold-set-in-git.md)).
