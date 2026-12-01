# Live forecasts run the evaluated models on serverless GPUs and are logged before outcomes exist

New filings are detected by polling EDGAR's Latest Filings feed within SEC fair-access limits and processed by the same Dagster assets as the backfill, with the Research models running in the same vLLM image on serverless H100 GPUs that scale to zero between filings, so the product always uses exactly the evaluated models.
Release-moment outputs target 15 minutes from EDGAR acceptance and Early reaction outputs 30 minutes from the end of the Early reaction window, because the free consolidated price feed is delayed by 15 minutes (see [ADR-0003](0003-data-sources.md)), at the 95th percentile including peak earnings season, because the product reports impact rather than trading signals.
Every live forecast is written to the Prospective forecast log before its outcome exists, and a daily hash of the log is committed to git, making the live forward test tamper-evident.

## Consequences

Deployed models stay frozen with online adaptive conformal recalibration; retraining produces a new, logged model version shown in the app.
Upcoming earnings dates come from an earnings-calendar API with a fallback estimated from each firm's reporting history, labeled as estimated in the app.
Monitoring alerts on pipeline failures, filings missing against the EDGAR daily index, coverage drift per Calibration group and latency breaches.
