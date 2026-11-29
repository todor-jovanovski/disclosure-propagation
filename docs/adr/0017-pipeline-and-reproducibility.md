# One Dagster asset graph runs both the backfill and the live pipeline; cached model outputs are the record

Every dataset is a Dagster asset partitioned by filing, Event or year, and the same definitions run the historical backfill and the live pipeline (sensors on new EDGAR filings), so the product cannot drift from the research.
Research models are self-hosted with vLLM on H100-class GPUs in batch-invariant mode, because hosted providers may quantize or swap weights and ordinary GPU inference is not reproducible across batch sizes; the content-addressed output cache, keyed by model hash, prompt version and input hash, is the record results rest on, and reruns report their agreement with it.
MLflow tracks model runs, and every result carries a Run manifest.

## Considered Options

- Airflow: schedules tasks rather than datasets and lacks asset partitions and lineage.
- Prefect: weaker partitioning and lineage for a partitioned backfill.
- Hosted inference providers for the Research models: rejected because exact weights cannot be guaranteed.

## Consequences

The repository is a monorepo with `pipeline/`, `api/`, `apps/mobile/`, `apps/web/`, `packages/shared/` (see [ADR-0020](0020-application-stack.md)) and `docs/`; Python uses uv, ruff, pyright and pytest.
Dagster asset checks (schema, value ranges, coverage, leakage) block downstream assets when they fail.
