# Bitemporal Parquet tables queried with DuckDB, a DuckDB file for serving, no graph database

Every fact carries a Valid time and a Knowledge time, corrections are appended rather than overwritten, and every as-of query filters on Knowledge time, which is how Prediction moments are enforced in data.
Raw files are immutable and content-addressed; derived tables are Parquet datasets computed with DuckDB and Polars; the app reads a DuckDB file published from the results.
Every result records the content hashes of the datasets it read, so it is reproducible from those hashes and the code commit.

## Considered Options

- DuckLake, with snapshots and time travel: deferred by [ADR-0022](0022-lean-scope.md), because immutable Raw files and deterministic steps already make results reproducible; it can replace the Parquet layout behind the same table interface.
- Apache Iceberg: needs a catalog service and offers nothing this project needs.
- PostgreSQL for serving: unnecessary for a single user reading precomputed results.
- PostgreSQL or TimescaleDB as the main store: suited to transactional serving, not to scans over many years of filings and prices.
- A graph database: Links are a table with Validity periods, dated network snapshots load into in-memory graph libraries, and the app's views are precomputed, so a graph database would add an operational system without solving a need.

## Consequences

Automated tests assert that no feature row has a Knowledge time later than its Prediction moment.
Raw documents are kept compressed with zlib under the SHA-256 of their content, which shrinks filed HTML about twelvefold and lets the full corpus's half a terabyte of documents fit on one machine's disk; archives stay as they came, so steps open them in place.
