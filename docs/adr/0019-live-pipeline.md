# Live forecasts run the evaluated models through the same steps and are logged before outcomes exist

New filings are detected by polling EDGAR's Latest Filings feed within SEC fair-access limits and processed by the same pipeline steps as the backfill, so the product always uses exactly the evaluated models.
The Research models run only on the in-house GPU machine; filings accepted while it is unavailable wait and are processed in order of acceptance when it returns.
Release-moment outputs target 15 minutes from EDGAR acceptance at the 95th percentile, including peak earnings season, because the product reports impact rather than trading signals.
Every live forecast is written to the Prospective forecast log before its outcome exists, and a daily hash of the log is committed to git, making the live forward test tamper-evident.

## Considered Options

- Serverless GPUs that scale to zero between filings: paid, and unnecessary with in-house GPUs.
- The author's Mac as a fallback for the Research models, processing only Events whose Source is linked to the watchlist: dropped on 9 December 2026, after gpt-oss-20b exhausted the 16 GB Mac's memory and froze it.

## Consequences

Filings accepted while the GPU machine is unavailable miss the 15-minute target, and the latency monitoring reports them.
Deployed models stay frozen with online adaptive conformal recalibration; retraining produces a new, logged model version shown in the app.
How the live filings carry on from the last bulk file kept, closing each filing date with EDGAR's daily index, and how silent pushes wake the app, is decided in [ADR-0025](0025-live-filings-and-silent-push.md).
Upcoming earnings dates come from the free tiers of Alpha Vantage and Finnhub, with a fallback estimated from each firm's reporting history, labeled as estimated in the app.
Monitoring alerts on pipeline failures, filings missing against the EDGAR daily index, coverage drift per Calibration group and latency breaches.
