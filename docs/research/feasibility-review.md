# Feasibility and scope review

Status: closed on 5 December 2026.
The review fitted the original scope to a budget of about $30 per month, one item at a time, until the author changed the constraints: the thesis is now optimized for completion speed, uses free data only and runs its language models on one low-end GPU ([ADR-0022](../adr/0022-lean-scope.md)).
This document records where each item ended.

## Final constraints

- No recurring spending: every data source is free.
- Language models run on in-house GPUs of unknown capacity, planned for the low end (one 16-24 GB GPU), with the author's Mac (Apple M3, 16 GB) for development and as a live fallback.
- Android and iOS developer accounts already exist.
- Completion speed is the main goal: scope is cut where compute, paid data or analysis load outweigh value, and every cut item is kept as [future work](../future-work.md).

## Outcome by item

| Item | Original assumption | Outcome |
|---|---|---|
| Daily prices and reference data | Sharadar Bundle with full history | Alpaca's free daily bars from 2016, with a ticker map from XBRL cover pages, archived SEC ticker files and Form 25 notices; Sharadar Prices ($19-39 per month) is the upgrade path |
| Intraday prices | Massive Stocks Advanced | Not needed with daily windows; Alpaca's free minute bars and quotes remain available for the deferred Narrow windows |
| Research model inference for full-corpus runs | gpt-oss-120b and a verifier on rented 80 GB GPUs | gpt-oss-20b, or gpt-oss-120b if an 80 GB GPU is available, on in-house GPUs with no verifier; about 1 billion input tokens |
| Live Research model inference | Serverless H100 GPUs | The in-house GPU machine, with the Mac as a fallback for Events linked to the watchlist |
| Main server | A rented dedicated server | The in-house machine or the Mac |
| Raw data backup | Object storage | Storage the author controls |
| Upcoming earnings dates | An earnings-calendar API | Alpha Vantage and Finnhub free tiers with a history-based fallback |
| Labeling panel | Two paid frontier models | The author labels every item from a Qwen3 pre-fill, with 20% labeled blind |
| Quality reference | Claude Opus through the paid API | Dropped; accuracy is measured against human labels only |
| Live side-by-side frontier comparison | A frontier model on live Events | Deferred |

Facts behind these outcomes, checked on 5 December 2026:

- Free hosted language-model tiers allow about 20 requests a day on Gemini and 200,000 tokens a day for gpt-oss-120b on Groq.
- gpt-oss-20b generates about 8 tokens per second on an Apple M3 with 16 GB.
- Kaggle offers about 30 free GPU-hours a week on two T4 GPUs, a fallback if in-house GPUs are unavailable.
- Alpaca's free plan includes the history of delisted stocks but no list of historical symbols.

## Author actions and gates

Before using in-house hardware:

- Written permission from the employer to run the project on its servers and GPUs, including who owns work done on them.
- Alpaca, Alpha Vantage and Finnhub licenses are personal, so their data stays in the author's own storage on those machines and is used only by the author.

Before ingestion:

- Free accounts and API keys for Alpaca, Alpha Vantage and Finnhub, stored in `.env`.
- A contact name and email for the User-Agent header SEC EDGAR requires, stored in `.env`.

Before any public release (see [ADR-0018](../adr/0018-personal-deployment.md)):

- Commercial or display licenses for every data source shown to other users.
- A legal review of whether portfolio-specific risk analysis for other users falls under investment-adviser rules.
- Written confirmation from the data vendors if examiners are to use the app hands-on.
