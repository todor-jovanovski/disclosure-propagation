# Thesis (working title)

Event-driven, uncertainty-aware analysis of how corporate disclosures propagate through company networks built from SEC filings.
Master's thesis in Data Science, delivered as a research pipeline with a cross-platform mobile app on top.
The app also carries three course projects: Smart Mobile Applications, Ambient Intelligence and Applied Machine Learning.

## Status

The scope was locked on 5 December 2026: lean scope, free data only, one low-end GPU ([ADR-0022](docs/adr/0022-lean-scope.md)).
Phase 1 (scaffolding) is done and phase 2 (the point-in-time foundation) is in progress: filings, companies, XBRL facts, the trading calendar, Events with Day 0 and the archived ticker files are built, and the cover pages that complete the ticker history are being fetched.
Prices, the Universe and abnormal returns wait for Alpaca API keys.
The cached language-model client is ready for extraction, which waits for access to the in-house GPU.

## Running the pipeline

```sh
cp .env.example .env   # then fill in the SEC contact and API keys
uv sync
uv run disprop steps                    # list steps in dependency order
uv run disprop run events --upstream    # build a step and everything it needs
uv run pytest                           # tests, including the leakage checks
```

Downloaded and derived data goes to `data/` (git-ignored); each step's output is one Parquet file per partition under `data/tables/`.

## Repository layout

- `src/disprop/`: the Python package: storage, the step runner and checks (`pipeline.py`, `tables.py`, `raw.py`, `checks.py`), data source clients (`sources/`) and pipeline steps (`steps/`).
- `tests/`: unit tests for every module.
- `docs/`: spec, decisions, pre-registration, future work, thesis notes and course documents.
- `apps/mobile/` and `packages/shared/`: the Expo app and its generated API client, created with the app (spec section 18, phase 4).

## Documents

- [Spec](docs/spec.md): the thesis and system specification.
- [Decisions](docs/adr): architecture decision records.
- [Glossary](CONTEXT.md): canonical domain terms.
- [Pre-registration](docs/preregistration.md): hypotheses and tests, frozen before outcomes are joined to Events.
- [Future work](docs/future-work.md): deferred parts of the design, each with its extension point.
- [Thesis notes](docs/thesis/notes.md): running notes for writing the thesis.
- [Course components](docs/courses): Smart Mobile Applications, Ambient Intelligence, Applied Machine Learning.
- [Feasibility and scope review](docs/research/feasibility-review.md): closed; how each budget item ended.
- [Scope research](docs/research/scope.md): literature map and the reasoning behind the research design.
- [Archived full design](docs/archive/full-design-spec.md): the design before the lean scope.
