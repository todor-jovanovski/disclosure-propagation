# One dedicated server on a private network, GPUs rented on demand

Dagster, DuckLake, PostgreSQL, the API, MLflow and the static web app run under Docker Compose on one dedicated Linux server with many cores, 128 GB of RAM and several terabytes of NVMe storage, because the single-machine engines fit the data scale and dedicated storage costs a fraction of cloud volumes.
GPUs are rented by the hour for backfill runs and used serverless for live inference; Raw data goes to object storage without egress fees, with nightly backups of the DuckLake catalog and PostgreSQL.
The API and web app are reachable only over a Tailscale private network with a device token, which also enforces the single-user deployment of [ADR-0018](0018-personal-deployment.md); push notifications travel through Expo's service and carry only the Event and its Expected impact.

## Consequences

Development runs on a sampled dataset on the author's machine with the same code and configuration.
CI runs on GitHub Actions once the author creates a private remote; until then the repository stays local.
iOS installs go through TestFlight, which needs an Apple Developer Program membership.
