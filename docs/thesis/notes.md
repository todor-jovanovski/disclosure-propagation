# Thesis notes

Running notes for writing the thesis, appended during implementation.
Each note is dated and filed under the chapter it serves, following the outline in [spec section 19](../spec.md#19-thesis-outline).
Record design decisions with their reasons, numbers worth reporting, surprising facts about the data, approaches that failed and why, figure ideas and references.

## 1. Introduction

- 2026-12-05: Scope history, useful for describing the approach: a full design (archived in `docs/archive/full-design-spec.md`), then a fit to a budget of about $30 per month, then the lean scope under completion speed, free data and one low-end GPU (ADR-0022).
  The core claim, that disclosure content decides how a shock spreads along links, survived every cut.

## 2. Background

- 2026-12-05: The literature map is in `docs/research/scope.md`.
  Chapter 9's delivery section needs calm technology (Weiser and Brown 1996) and work on notification interruptibility and receptivity, still to be collected.

## 3. Data and point-in-time engineering

- 2026-12-05: All data is free.
  Alpaca's free plan has consolidated daily bars from 2016 including stocks later delisted, but no list of historical symbols (Alpaca community forum, December 2025), so tickers come from XBRL cover pages, archived SEC ticker files and SEC's current ticker list, and listing end dates from Form 25 notices.
- 2026-12-05: Cover-page trading symbols and their Inline XBRL tags became mandatory for fiscal periods ending on or after 15 June 2019 (large accelerated filers), 2020 (accelerated filers) and 2021 (all others), under SEC Release 33-10618.
  Before that, symbols are tagged only voluntarily, which is the source of the survivorship gap to measure.
- 2026-12-05: Alpaca's bars take an `adjustment` parameter (`raw`, `split`, `dividend`, `spin-off`, `all`); returns use `all`.
  The `feed` must be set to `sip` explicitly, because Alpaca's FAQ says the default falls back to IEX without a paid plan.
- 2026-12-05: Alpaca's `asof` resolves a symbol to its company as of a date and returns that company's whole history under the queried symbol, so FB with an early `asof` also returns the META-era bars.
  One query per company and share class therefore covers renames, and a delisted company needs only one ticker and a date at which it was valid.
- 2026-12-05: `acceptanceDateTime` in SEC's submissions JSON is true UTC despite folklore that it is Eastern time with a wrong `Z`: Apple's earnings 8-Ks accepted at 16:30 Eastern show 20:30Z in summer and 21:30Z in winter, matching the filing index pages.
  Day 0 depends on this.
- 2026-12-05: SEC's nightly bulk files were 1.58 GB (submissions) and 1.43 GB (company facts) on 5 December 2026.
  The submissions file holds 1,538,616 filings of the project's forms since 2015, across all filers; parsing it takes about 3 minutes and 1.1 GB of memory on the M3.
- 2026-12-05: Three filings appear twice in the bulk file, identical, once among a filer's recent filings and once on its older-filings page; identical copies are dropped and conflicting ones would fail the uniqueness check.
- 2026-12-05: Before mandatory tagging, many filers already tagged their trading symbol on the XBRL cover page (EDGAR's rendered `R1.htm`): Sears Holdings shows `SHLD` in its 2015-2018 10-Ks before its 2018 delisting, and Facebook `FB` in 2015 and `META` by 2026.
  TSMC's 2015 20-F has no XBRL, because foreign IFRS filers began XBRL later.
  This is the free source of ticker history, at one small request per annual report.
- 2026-12-05: Voluntary cover-page tagging is partial: of 7,257 XBRL annual reports accepted in 2015, 2,666 (37%) tag a trading symbol, and none tag an exchange or security title, which became mandatory with the 2019-2021 cover-page rules.
  Many of these filers were never exchange-listed, so the share among listed firms is higher; the Universe step measures it.
- 2026-12-05: The Internet Archive holds 97 captures of SEC's `company_tickers.json`, at most one a month, from August 2017 to December 2026 (985,926 ticker rows, 33,033 distinct tickers, 20,530 CIKs), a dated ticker-to-CIK map that covers firms delisted after mid-2017 even when they never tagged their cover page.
  Firms delisted between January and July 2017 without a tagged cover page remain the gap.
  One 2020 capture starts with a UTF-8 byte-order mark, which JSON parsers reject.
- 2026-12-05: SEC's servers answer some requests for rendered cover pages with 502 or 504 under sustained load (about 0.2% of 2015 pages with eight parallel workers); nearly all succeed when retried minutes later, and some 504s are served instantly from a cache.
  Four workers reach SEC's rate limit with fewer errors, and failed pages are retried on the next run while fetched pages stay cached.
- 2026-12-05: EDGAR renders report pages such as `R1.htm` on demand: a folder listing omits pages not yet rendered, and requests can answer 502 or 504 for minutes while rendering, then succeed.
  A first version treated a persistent 502 plus a missing listing entry as "never rendered", which was wrong, as two such pages later downloaded; now a short retry budget defers such pages to the next run, and only a 404 marks a page as missing.
  Fetching all cover pages since 2015 (81,823 pages) took about 4.3 hours at about 5 pages a second, and the automatic second pass completed every year.
- 2026-12-05: 124 annual reports flagged as XBRL by EDGAR return 404 for their cover page; samples show folders without any XBRL files, mostly 20-F and 40-F filings from 2016-2017.
- 2026-12-05: The ticker map (`listings`) holds 31,003 pairs of company and common-equity ticker across 20,967 CIKs; 13,986 CIKs have only tickers that are no longer current, the delisted, acquired or renamed firms a current-ticker approach would lose.
  For Earnings Events since 2017 (all filers, including over-the-counter ones), the company has a known ticker for 97-98% of Events, and a ticker observed within a year of the Event for 91% in 2017-2018 and 97-98% from 2019.
  The survivorship measure proper, restricted to exchange-listed firms, needs the price data.
- 2026-12-05: The NYSE calendar comes from the open-source `exchange_calendars` package (XNYS), including early closes and unscheduled closures such as 9 January 2025; 2025 has 250 sessions.
- 2026-12-05: Of 215,962 earnings 8-Ks since 2015 (all filers), 87.5% are accepted on their Event date in Eastern time, 10.7% one to four trading days later, and 0.8% later still.
  Samples of the last group show fiscal period ends entered as the report date, a filer error.
  Timing earnings purely from acceptance, as first specified, would have put Day 0 after the reaction for the 10.7% released before filing, so those are timed from the Event date like Material Events, with the window running through the first session after acceptance (spec 4.2).
- 2026-12-05: EDGAR's filing date moves filings accepted after 17:30 Eastern to the next business day, which inflated lags by a day when computed from it; timing uses the Eastern acceptance date instead.
- 2026-12-05: Material Events since 2015: Filing lag median 2 trading days, 90th percentile 4, 99th percentile 19; 3.3% exceed the four-day deadline and fall back to acceptance timing.
  Item 5.02 dominates the candidates (140,003 8-Ks whose only material item is 5.02 await CEO or CFO classification), against 2,404 non-reliance, 2,373 exit-cost, 1,334 bankruptcy, 782 impairment and 59 cybersecurity 8-Ks.
- 2026-12-05: SEC did not maintain `company_tickers.json` before July 2020, so archived captures from that period date a ticker only loosely.
  From August 2017 to September 2019 the file gained 14 company-ticker pairs and lost 10, and 13 of its 19 later captures in that period were identical to the one before.
  It was regenerated in October 2019 (8,018 pairs added), changed by only 314 pairs over the next eight months, and was regenerated again in July 2020 (8,225 pairs removed, 3,018 added).
  Since then all but two captures differ from the one before, each by more than 150 pairs.
  A capture before July 2020 therefore shows that the file still listed a ticker, not that the ticker was valid on that date, so the ticker coverage reported above for Events before mid-2020 is an upper bound.
  7,626 of the 31,003 company-ticker pairs (6,205 CIKs) rest only on such captures, with no cover page and no current listing; many are probably over-the-counter tickers without consolidated bars, which the price step will show.
  For the rest, the last sighting is not a safe Alpaca `asof` date, the returned history needs a check against the company's own filing dates, and listing end dates must come from Form 25 notices and the last bar.

## 4. Measuring the company network (RQ1)

- 2026-12-05: The Gold set pre-fill uses Qwen3 because its undocumented cutoff rules it out as a Research model, so no candidate is graded against labels anchored on its own output; 20% of items are labeled blind to measure anchoring (ADR-0012).
- 2026-12-05: Recall in annual reports is pooled: relationships found by the Research model, the pre-fill model and the author's review, the standard pooling approach of information-retrieval evaluation.

## 5. Typing disclosure content (RQ2)

- 2026-12-05: Reported figures at Release come from the press release itself, because 8-K earnings exhibits carry no XBRL financial statements; the 10-Q or 10-K filed weeks later supplies the XBRL facts that check them automatically.
- 2026-12-05: Open question for the Shock card step: a firm can file several Item 2.02 8-Ks for one fiscal period (a preliminary release, then the full one, or a re-furnished presentation).
  The `events` table keeps every one; the fiscal period from the Reported figures will decide which is the first disclosure of the period, as the glossary defines an Earnings Event.
- 2026-12-05: The Event date of an 8-K is its cover-page "date of earliest event reported" (`reportDate` in SEC's JSON).
  A report date after the filing date is a filer error and falls back to the acceptance date.

## 6. Propagation (RQ3)

## 7. Forecasting calibrated impact (RQ4)

- 2026-12-05: With Events from 2017 and at least three training years, walk-forward testing starts in 2020, so the COVID crash and the 2022 drawdown are both out-of-sample years for calibration.

## 8. Lookahead and robustness

- 2026-12-05: gpt-oss-20b and gpt-oss-120b have a June 2024 training cutoff and Gemma 3 an August 2024 cutoff, so the Final holdout starts in November 2024 and holds about two years of lookahead-free Events by the end of 2026.

## 9. The system

- 2026-12-05: Course components: the mobile app is the Smart Mobile Applications project, context-aware delivery the Ambient Intelligence project, and the Predictive track with calibration the Applied Machine Learning project (spec 1.3).
- 2026-12-05: Compute facts checked: free hosted model tiers are far too small (about 20 requests a day on Gemini's free tier, 200,000 tokens a day for gpt-oss-120b on Groq's); gpt-oss-20b runs at about 8 tokens per second on an Apple M3 with 16 GB (Ollama, August 2026); Kaggle offers about 30 free GPU-hours a week on two T4s.
  The whole language-model workload is about 1 billion input tokens, a few days on one low-end GPU.

## 10. Discussion, limitations and future work

- 2026-12-05: Deferred items and their extension points are in `docs/future-work.md`; the limitations list is in spec section 20.

## Figures to make

- The pipeline from a filing to the phone.
- Network coverage over time, by Link type and by which firm disclosed the Link.
- Coverage of the ticker map for delisted firms by year.
- Calibration per Calibration group over time, through 2020 and 2022.
- Delivery decisions on a timeline during the field study.

## Numbers to report

Filled in during implementation.
