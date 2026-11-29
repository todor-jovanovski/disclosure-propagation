# Bitemporal lakehouse on DuckLake, PostgreSQL only for serving, no graph database

Every fact carries a Valid time and a Knowledge time, corrections are appended rather than overwritten, and every as-of query filters on Knowledge time, which is how Prediction moments are enforced in data.
Data flows through five layers: immutable content-addressed Raw files, then Staged, Features and Results tables in DuckLake (Parquet data, SQL catalog, snapshots and time travel), computed with DuckDB and Polars; PostgreSQL holds only what the app reads.
Every experiment records the DuckLake snapshot it read, so a result is reproducible from snapshot ID and code commit.

## Considered Options

- Apache Iceberg: more established, but it needs a catalog service and offers nothing this project needs beyond DuckLake 1.0.
- PostgreSQL or TimescaleDB as the main store: suited to transactional serving, not to scans over terabytes of documents and intraday data.
- A graph database: Links are a table with Validity periods, dated network snapshots load into in-memory graph libraries, and the app's one- and two-hop views are precomputed, so a graph database would add an operational system without solving a need.

## Consequences

Intraday quotes are fetched per Narrow window through the vendor API and cached in Raw instead of bulk-loading tens of terabytes.
Automated tests in continuous integration assert that no feature row has a Knowledge time later than its Prediction moment.
