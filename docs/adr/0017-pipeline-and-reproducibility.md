# One set of pipeline steps runs both the backfill and the live pipeline; cached model outputs are the record

Every dataset is produced by a pipeline step partitioned by filing, Event, corpus or year, registered in one registry and run by a small runner that recomputes only stale partitions; the live pipeline calls the same steps on new filings, so the product cannot drift from the research.
Research models are self-hosted behind an OpenAI-compatible server: vLLM on the in-house GPU machine, in batch-invariant mode where the GPU supports it.
The content-addressed output cache, keyed by model hash, runtime, prompt version and input hash, is the record that results rest on, and reruns report their agreement with it.
Every result carries a Run manifest.

## Considered Options

- Dagster: asset lineage, partitions and sensors, deferred by [ADR-0022](0022-lean-scope.md) because a single-machine pipeline needs only a step registry; the steps are plain functions, so they can become Dagster assets later.
- Airflow and Prefect: schedule tasks rather than datasets, with weaker partitioning and lineage.
- MLflow: deferred; Run manifests in JSON cover one author's experiments.
- Hosted inference providers for the Research models: rejected because exact weights cannot be guaranteed.
- llama.cpp on the author's Mac as a fallback for live filings: dropped on 9 December 2026, after gpt-oss-20b exhausted the 16 GB Mac's memory and froze it.

## Consequences

The repository is a monorepo: the Python package `disprop` in `src/` (pipeline, models and the API), `apps/mobile/`, `packages/shared/` and `docs/`; Python uses uv, ruff, pyright and pytest, and TypeScript uses pnpm workspaces.
Checks on schema, value ranges, coverage and leakage block downstream steps when they fail.
A partition's fingerprint covers what it reads as known at its Knowledge time, and a step can read nothing else while it computes (a lookup built once, such as the Resolver, reads a whole table declared as known at a moment and filters to that moment itself), so a new SEC snapshot recomputes the tables built on it but leaves earlier per-filing partitions current, and an incremental build still equals a fresh one.
Those digests hash rows with Polars, whose row hashes are stable only within one version, so Polars is pinned exactly and an upgrade counts as a version change of every step that declares rows: it recomputes them all.
