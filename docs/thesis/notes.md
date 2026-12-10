# Thesis notes

Running notes for writing the thesis, appended during implementation.
Each note is dated and filed under the chapter it serves, following the outline in [spec section 19](../spec.md#19-thesis-outline).
Record design decisions with their reasons, numbers worth reporting, surprising facts about the data, approaches that failed and why, figure ideas and references.

## 1. Introduction

- 2026-12-05: Scope history, useful for describing the approach: a full design (archived in `docs/archive/full-design-spec.md`), then a fit to a budget of about $30 per month, then the lean scope under completion speed, free data and one low-end GPU (ADR-0022).
  The core claim, that disclosure content decides how a shock spreads along links, survived every cut.
- 2026-12-09: Title chosen: "Does What a Company Discloses Shape How Its Suppliers, Customers and Competitors Are Repriced? Company Networks from SEC Filings and Calibrated Risk Forecasts".
  The main title states the RQ3 question in plain words and says the subject is stock prices; the subtitle names the instrument (RQ1) and the deliverable (RQ4), with RQ2 implicit in "what a company discloses".
  The earlier proposal ("Disclosure Propagation: Typed Shocks, ...") used project jargon and never said it concerned stock prices.
  "Risk" appears only in the subtitle, because the main question concerns sign and size and Competitors often gain; the introduction must define it as in ADR-0001, the calibrated two-sided spread of outcomes, not only losses.
  "Risk forecasts" rather than "risk assessment", because RQ4 produces out-of-sample quantile forecasts whose coverage is tested with the value-at-risk backtests of Kupiec (1995) and Christoffersen (1998), while "risk assessment" suggests a qualitative rating process.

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
- 2026-12-08: Even the maintained ticker file lags renames and delistings by weeks: it still listed FB for Meta on 3 July 2022, after the switch to META on 9 June, and COR for CoreSite on 3 January 2022, after its acquisition closed in December 2021.
  A symbol's first sighting is therefore a safe date to resolve it at and its last is not, so `valid_on` uses the first sighting in the maintained file, else the latest cover page, else the first stale sighting.
- 2026-12-08: Alpaca's adjusted bars apply dividends by ticker, not by security.
  Cencora (formerly AmerisourceBergen), queried under its later ticker COR, inherits the 24 dividends CoreSite paid under COR from 2016 to 2021, each a false daily return of 0.6-1.3%, while the same history queried as ABC is correct.
  Raw and split-adjusted bars are identical under either ticker, so returns are computed from raw bars and each security's own corporate actions, matched by the ticker the security held on each action's date.
  The handoff's plan of querying each company's latest ticker would have inherited such dividends for every renamed company whose new ticker had an earlier owner.
- 2026-12-08: A delisted ticker's history can continue: Sears Holdings' series under SHLD trades until 23 October 2018, carries zero-volume placeholder bars at the last price until November 2020, and then the trades of an unrelated fund that took the ticker.
  Histories are therefore split wherever more than ten sessions pass without a trade, and a query keeps the segment around its date if its company filed with the SEC while that segment traded.
- 2026-12-08: Alpaca's corporate actions for 2016-2026 hold 396,673 records: 377,436 cash dividends, 5,881 reverse and 991 forward splits, 3,781 renames, 3,250 stock and 2,115 cash mergers, 259 mixed mergers, 253 spin-offs and 535 worthless removals.
  Merger terms give final returns for acquired firms (Xilinx holders received 1.7234 AMD shares, Twitter holders $54.20 in cash), and worthless removals mark total losses.
- 2026-12-08: SIC codes over time come from SEC's Financial Statement Data Sets, whose submissions table records each XBRL filing's SIC code "as of the filing date", one download of 65-120 MB per quarter instead of one request per filing header.
  Their acceptance times are US Eastern and match EDGAR's to the minute.
  Filings without XBRL, mostly foreign issuers' annual reports before IFRS tagging, are missing, and the current code from the submissions snapshot closes each history.
- 2026-12-08: The Kenneth French library's daily factors ran through 30 September 2026 when downloaded on 8 December, a lag of about two months, so live Drift abnormal returns need the market model until the factors catch up.
- 2026-12-08: Prices: 22.9 million raw daily bars from 14,923 symbol queries with data, fetched in 28 minutes within Alpaca's free limit of 200 requests a minute.
  13,839 of the 31,003 company-ticker pairs were matched to 11,798 securities of 10,579 companies; 16,081 returned no consolidated bars, mostly over-the-counter tickers, and 1,083 traded only while their company was not filing with the SEC.
  1,680 securities changed ticker at least once, and 435 were found by more than one company (holding-company reorganizations, a parent and a subsidiary filing one annual report, dual listings).
- 2026-12-08: Alpaca resolves an old ticker sometimes to the security's whole history (FB) and sometimes only up to the rename (WISH, renamed LOGC in 2024), so histories are identified by their first five bars, which also stay fixed as daily bars arrive, and the longest history of each is kept; this merged 225 cut-off duplicates.
  A security's ticker on each date follows Alpaca's rename records, checked against its sightings: 1,402 of its 1,831 ticker switches match a record exactly.
  Some renames are missing from the records: Prana's switch from PRAN to ATHE (Alterity) in 2019 has none, while SEC's ticker file listed PRAN until January 2021, so without a record the tickers follow the order of their first sighting.
- 2026-12-08: SEC's ticker file lists tickers before trading starts and, even in the regenerated file of July 2020, after it ends: WK Kellogg's KLG two months before its spin-off, AIRO two years before its IPO, and Farmers Capital's FFKT two years after its acquisition.
  A query's date can therefore lie far outside its security's trading, so a query takes the nearest trading segment during which its company filed with the SEC, and that filing check is what rejects another company's history under a reused ticker.
- 2026-12-08: Validation of the returns: for 25 randomly drawn large stocks that never changed ticker, the total returns computed from raw bars and corporate actions match Alpaca's adjusted returns within 0.1 percentage point on every one of 2,747 sessions, the difference being Alpaca's rounding to cents.
  Event days check out: Apple's 4:1 split day +3.39%, GE's 1:8 reverse split, the GE HealthCare spin-off day +6.33% with the new shares valued at their first close, and Cencora unaffected on CoreSite's ex-dates.
- 2026-12-08: Of the sessions priced at $5 or more on both days, 0.015% show a return beyond 50% in either direction, and most are genuine, such as Abivax's +586% on its trial result on 23 July 2025.
  894 sessions are marked as likely bad prints, a move of more than 50% undone to within 10% the next session (one stock printed $0.0072 between closes of $26).
  Reverse splits of penny stocks whose recorded date misses the price jump remain, below the $5 filter.
- 2026-12-08: An engineering lesson: series keys were first built from a floating-point sum of closes, which a parallel aggregation can round differently between runs, so one history got two keys and a later step failed at random; sums of integer ten-thousandths are exact.
- 2026-12-08: Survivorship of the free ticker map: of the operating companies whose delisting notice (Form 25) was followed by deregistration (Form 15) within four months, prices were recovered for 2,524 of 2,624 delisted from 2016 on (96.2%; 2,522 after the 2026-12-09 symbol fix below), between 94% and 98% in every year, including 2016-2018 before cover-page tickers were mandatory.
  2015 shows 7% only because Alpaca's bars start in 2016.
- 2026-12-08: SIC codes moved for 1,754 companies over the period, and 705 of 1,928 blank checks later carried an operating code after their merger, which is why the Universe filters on the code as of each session.
  Companies without any SIC code in SEC's data are business development companies (Ares Capital, Main Street) and closed-end funds, the investment entities the Universe leaves out.
- 2026-12-08: The Universe holds 4,627 companies on 1 June 2016, 5,443 on 1 June 2023 and 5,148 on 7 December 2026 (4,626, 5,437 and 5,146 after the 2026-12-09 symbol fix below).
  Berkshire reports its share count in Class A units, so market capitalization values the shares at the highest price per ordinary share among a company's classes ($1.42 trillion on 7 December 2026).
  TSMC's cover page tags TSM as "Common Shares" although each ADS represents five, so a 20-F filer's ratio counted as known only when its title stated one, which left 712 of the 1,041 20-F filers in the Universe without a market capitalization (resolved on 2026-12-09 from Form F-6, below).
- 2026-12-09: Depositary ratios come from Form F-6, the registration of a depositary share program, and its amendments, which state the ratio and register every change: 1,648 F-6 filings of 576 companies (since 1999), of which 1,209 state a readable ratio (471 companies).
  Ratios: one share per ADS in 442 filings, two in 149, five in 102, ten in 78, and half a share (two ADSs per share) in 45.
  They track real changes: Toyota from 2 to 10 shares per ADS with its 2021 stock split, Alibaba from 1 to 8 after its 2019 subdivision, AstraZeneca from 1 to 0.5, and a micro-cap that raised its ratio repeatedly to keep its listing price, to 5.85 million shares per ADS by 2026.
  A foreign issuer without any F-6 lists its ordinary shares directly (ASML, Check Point, Philips), which replaced the rule that left every 20-F title without a stated ratio unknown.
  EDGAR's archive ignores HTTP range requests (a 20-F's first 200 KB came back as the whole 6 MB document), so reading ratios from 20-F text would have meant downloading every 20-F in full; the F-6 route needed about 4,500 small documents.
  A ratio is read only from statements that tie a number to shares ("each American Depositary Share representing four (4) ordinary shares"), because deposit agreements also say "a specified number of shares" and "an integral number of Deposited Securities"; a filing without a readable ratio leaves the ratio unknown until the next one, since such filings often register a ratio change (Alibaba's in 2019).
  Of the Universe's 20-F filers on 1 June 2023, 153 of 903 lack a market capitalization (before: 619; 152 of 902 after the filing rule below), 58 of them for want of a share count, which the company-facts file omits when filers tag shares by class; across the Universe 268 of 5,437 lack one (before: 731; 262 of 5,412 after the filing rule), and TSMC is valued at $513 billion, ASML at $287 billion and Toyota at $194 billion.
- 2026-12-09: Symbols that extend another symbol of the same company by Nasdaq's suffixes for warrants, units, rights and preferred series (GIWWW, NFEGP, MCHPP) are no longer common equity; this removed 677 company-symbol observations, the Universe on 1 June 2023 lost 6 false members (5,437), and the delisting recovery went from 2,524 to 2,522 of 2,624.
- 2026-12-09: Reused tickers made companies trade for years after they stopped filing: SunGard's SDS is a ProShares fund since long before SunGard's last filing in 2015, FMC Technologies' FTI became TechnipFMC's, American Greetings' AM Antero Midstream's, Blue Buffalo's BUFF an Innovator fund, Randgold's GOLD Barrick's.
  SEC's stale ticker file keeps mapping such tickers to the old company, so a company now leaves the Universe once it has filed nothing for 400 days; this removed 414,920 company-sessions, and the Universe holds 4,626 companies on 1 June 2016, 5,412 on 1 June 2023 and 5,103 on 7 December 2026.
- 2026-12-09: Some companies still carry a fund's or a note's prices while they file, which the return-correlation network exposed (Apple's most correlated "companies" in early 2022 included Magellan Copper & Gold and Sector 10): a shell whose old cover page listed MGC, now Vanguard's Mega Cap ETF; Sector 10 mapped to SECT, a sector-rotation ETF; and Bank of Montreal, whose own cover page and SEC's ticker file list its MicroSectors exchange-traded notes, so the notes' dollar volume made FNGU (renamed FNGA in 2025) BMO's primary class from July 2020.
  Excluding every sighting of a symbol that any cover page titles as another security removed the notes but also 25 delisted companies whose share titles say neither common nor ordinary, so it was withdrawn; the fix needs exclusion at the level of the security (every symbol of a security titled as notes) and SEC's ticker file of funds (`company_tickers_mf.json`) for ETFs.
- 2026-12-09: Fixed: every security now has a kind, and only equity belongs to a company; of 11,349 securities, 352 are notes and 354 funds.
  A security is notes when a company that found it titles one of its symbols on every cover page as notes or debt (Microsoft lists its notes under MSFT, so a symbol that any title calls shares stays equity), and a security still trading is a fund or notes when Alpaca's asset list names it so or when SEC's fund ticker file lists its symbol.
  Each source catches what the others miss: Earth Science Tech, an over-the-counter company, carried Innovator's UNOV ETF, which SEC's fund file never listed; Energy Fuels' and NexMetals' Canadian symbols EFR and NAN are Eaton Vance and Nuveen funds in the US; and the cover-page rule misses some listed notes, such as Southern Company's, CMS Energy's and Sempra's junior subordinated notes, which Alpaca's names catch.
  SEC's fund file keeps the symbols of funds that closed: it still lists SPCX, a SPAC ETF's symbol that SpaceX took at its June 2026 listing, and IA, which Innovative Solutions & Support took in August 2026, so a fund symbol that SEC's company file also lists, or whose Alpaca name says common stock, stays equity.
  Funds and notes that stopped trading before the snapshot are recognized only by their cover-page titles: Hartman vREIT XXI, a non-traded REIT, still carries the HART ETF from its launch in January 2021 until it stopped trading in August 2025; SEC's fund file has 21 archived captures since July 2021 that could recognize such cases.
  The Universe holds 4,611 companies on 1 June 2016, 5,392 on 1 June 2023 and 5,074 on 7 December 2026, and Bank of Montreal's primary class is BMO throughout; the delisting recovery fell from 2,522 to 2,519 of 2,624, three recoveries that rested on a fund's or notes' prices (Blue Buffalo via the Innovator fund on BUFF, Arlington Asset and Argo Group via their notes).
- 2026-12-08: Dimson market-model betas look textbook at the end of 2019 (Apple 1.42, Walmart 0.39, Procter & Gamble 0.43, NVIDIA 2.38, JPMorgan 1.06), and SPY's daily returns correlate above 0.99 with the Fama-French market every year; yet in the year to November 2026 Walmart's daily returns were uncorrelated with SPY.
- 2026-12-10: Decision: every 8-K containing Item 2.02 and every 6-K earnings release is an Earnings Event, replacing "the first disclosure of a fiscal period's results", which ADR-0002 contradicted in its own next clause.
  Several Item 2.02 8-Ks per fiscal period are common: in the development sample 56 of 765 earnings 8-Ks (7%) follow the same firm's previous one within 45 days, and across all filers since 2017, 9% within 45 days and 15% within 60 days (0.6% on the same day).
  In the sample they are preliminary results (NVIDIA's August 2022 revenue of $6.70 billion against an outlook of $8.10 billion, AMD in October 2022, Super Micro before nearly every release of 2022-2023, Ford, Howmet and GE in April 2020), Tesla's quarterly production and deliveries (16), guidance reaffirmed at investor meetings (CVS), segment recasts (McKesson, Walgreens) and conference slides (Visteon).
  Item 2.02 covers any release of a completed period's results "including any update of an earlier announcement or release", so the first-disclosure rule would have made Tesla's delivery report the Earnings Event of every quarter and none of its earnings releases, and would have dropped Super Micro's full releases with their guidance; it also needed each filing's fiscal period, one more point of failure.
  Each Earnings Event is flagged by kind (scheduled release, preliminary release or update), and Novelty against the Source's earlier statements discounts what an earlier one already said.
- 2026-12-10: Decision: a 6-K is an Earnings Event when it releases new results for a completed period, monthly figures included, or new guidance, so the 6-K side matches Item 2.02, under which Tesla's quarterly deliveries are Events.
  The first rule accepted only a completed fiscal period's results and so left out TSMC's monthly revenue reports, 12 a year ("revenue for February 2022 was approximately NT$146.93 billion, a decrease of 14.7 percent from January 2022 and an increase of 37.9 percent from February 2021"), from the hub of the sample's semiconductor chain; in the full corpus the same applies to other Taiwanese issuers and to Chinese carmakers' monthly deliveries.
  Re-furnished results, board resolutions approving statements already released, presentations of results already released and notices stay out: a 6-K has no item by which the filer marks a results disclosure, so without this line every 6-K that mentions results would become an Event with nothing new.
  The keyword screen (version 2) now passes a 6-K that names a period, a month with revenue, sales or deliveries, or guidance, together with a results term: 230 of the sample's 350 6-Ks (167 before), among them all 48 of TSMC's monthly revenue reports of 2020-2023, which only the monthly pattern catches.
  The classification task is renamed from earnings_release to earnings_event (version 2), because the glossary avoids "earnings release" as a name for an Earnings Event.
- 2026-12-10: Decision: a Source's disclosures whose Announcement windows overlap form one Event, with the earliest Day 0, the window through the latest end, the Earnings class if any of them is an Earnings Event, and all of their content, so no reaction is counted twice and nothing is dropped.
  Among all filers' 8-K Events since 2017, counting every 5.02-only 8-K before classification (so an upper bound), 21,776 of 297,977 (7%) overlap another of the same Source and would form 10,587 Events; only 6,966 share an exact Day 0, and the rest overlap because a Material Event's window runs from its Event date to the first session after acceptance.
  Merging only an exact shared Day 0 would still count a Tuesday earnings release twice when an officer change dated Monday is filed on Thursday.
  Magna files its earnings release, statements and MD&A as separate 6-Ks on the same afternoon: 54 of the 60 sample 6-Ks that pass the earnings screen and share a filer and day with another are Magna's.
  Built as the `events` table per corpus, after classification; the per-filing table of every filer's 8-Ks with Event items, used for the Baseline ranges and the corpus selection, is now `event_filings`.
  A document filed after the close is its own Event on the next session unless an earlier window still covers that session, so Magna's companion 6-Ks merge with the morning release only when accepted before the close, as most are (19:55 UTC in February is 14:55 Eastern).
- 2026-12-10: 6-K timing: spec 4.2 first timed a 6-K from the earlier of its home-market release time, when stated, and its acceptance, but releases state a date, not a time, so a 6-K is timed like an 8-K with its release's dateline ("HSINCHU, Taiwan, R.O.C. - March 10, 2022 -") as its Event date.
  Acceptance rarely lags the home release: of the sample's 230 6-Ks that pass the earnings screen, 136 have a dateline, 5 are timed from it because they were filed one to four sessions later (TSMC's October 2023 revenue report, released on Friday 10 November and filed on Monday), and 1 dateline lies beyond four sessions (ASML's AGM results) and falls back to acceptance; TSMC accepts 98 of its 103 screened 6-Ks before 9:00 Eastern.
  A dateline must follow a place name's comma or a dash: without that rule, balance-sheet cells such as "[issued: 300,614,178; December 31, 2020 - 300,527,416]" in Magna's statements were read as datelines.

## 4. Measuring the company network (RQ1)

- 2026-12-05: The Gold set pre-fill uses Qwen3 because its undocumented cutoff rules it out as a Research model, so no candidate is graded against labels anchored on its own output; 20% of items are labeled blind to measure anchoring (ADR-0012).
- 2026-12-05: Recall in annual reports is pooled: relationships found by the Research model, the pre-fill model and the author's review, the standard pooling approach of information-retrieval evaluation.
- 2026-12-08: The development sample is 48 firms in six supply chains (Apple and handset chips, semiconductors and equipment, autos, aerospace, retail and consumer goods, drug distribution) with Events of 2021-2023.
  The years precede the Training cutoff, are dense in supply-chain disclosures (the chip shortage, then destocking) and fall after mandatory cover-page tagging.
  The sample includes 20-F and 6-K filers (TSMC, ASML), a 40-F filer (Magna), an acquisition (Xilinx), a bankruptcy (Bed Bath & Beyond), a rename (AmerisourceBergen to Cencora) and a spin-off (GE HealthCare).
  Gold set test items come from other firms, because tuning prompts on a firm's reports makes its other reports easier through shared wording and counterparties (ADR-0012).
- 2026-12-08: Annual reports are sectioned by code written for this project rather than with edgar-crawler, which the earlier spec named: edgar-crawler is licensed GPL-3.0, which would bind the repository's license, and 20-F and 40-F need their own sectioning anyway.
  A report whose expected sections are not found is passed whole to the passage filter, so a sectioning failure costs compute, not recall.
- 2026-12-09: The development sample's annual reports for 2020-2023 are 190 filings (178 10-K, 8 20-F, 4 40-F; Xilinx has two before its acquisition), fetched in 2 minutes: 190 reports (793 MB of HTML), 62 exhibits with report text and 185 subsidiary lists.
  Report text hides in exhibits: Clorox's MD&A and financial statements are its 10-K's Exhibit 99.1, and Magna's 40-F carries its Annual Information Form as Exhibit 1 and its MD&A and statements as Exhibits 2 and 3 (2022-2023), so the fetch keeps every 40-F exhibit and a 10-K's Exhibits 13 and 99.
- 2026-12-09: Sectioning split 166 of 178 10-Ks and 4 of 8 20-Fs at their item headings; the rest are kept whole by design: GE, Intel and Cardinal Health organize their 10-Ks by their own headings with a Form 10-K cross-reference index at the end, ASML's 20-F follows its annual report's structure, and 40-F text sits in exhibits.
  Headings vary more than expected: "Item 1.A.", "Item 1 | A." split across table cells, "Items 1 and 2.", running headers such as "Item 2. Properties (Continued)", cover-page check boxes ("Item 17 [ ] Item 18 [x]") and cross-references after the signatures ("Item 8 (a)(2) of Form 10-K").
  A first rule, a run of headings with few blocks between them, mistook the start of the body for the table of contents when the contents list the notes to the financial statements (GM); the table of contents is now the first rising run of headings that lists the business item, holds at most 1,000 characters per heading and after which the item order falls back.
  32 10-Ks (Ford, KLA, Hexcel among them) only point from Item 8 or Item 7 to pages after the signatures, so the report is also kept from its exhibits item to the end.
  Kept sections average 46,000 characters for Item 1, 72,000 for 1A, 72,000 for 7 and 128,000 for 8.
- 2026-12-09: The kept text of the 190 reports holds 137,623 passages (70 million characters, about 18 million tokens).
  The lexical filter selects 21,649 passages (15.7%) with 17.6 million characters (25.1%), so extraction reads about a quarter of the kept text.
  Selection rates differ by section: about a third of business description passages, and a sixth or fewer of risk factors, MD&A, whole reports and financial statement passages.
  Without a Gold set yet, a proxy for recall: of 2,543 passages in which one sample firm names another (the six supply chains name each other often), 89.6% are selected, 97-98% in Items 1 and 1A; most misses are not relationships (opioid litigation lists naming distributors, "Target allocation" of pension assets, "GM" for gross margin).
  Words that first failed and were added: deliveries, shipsets, production, programs and platforms ("Deliveries to Boeing increased to 867 shipsets"), and leases (CVS leases pharmacy space in Target stores).
- 2026-12-09: Organization names are the filter's hard part, because filings capitalize segments ("Retail", "Pharmacy Services"), defined terms ("Purchaser Agent"), products, places and regulators.
  A capitalized word is treated as a proper noun only if the same report never writes it in lower case, which keeps "Huawei" and drops "Retail"; known SEC names rescue companies named with ordinary words ("Target", "Applied Materials", "General Motors"), and acronyms count only when known ("TSMC") or defined in the report, because three-letter acronyms of listed companies collide with technical ones (PBM, ISG, DFS).
  A lone word that starts a sentence counts only if the report also capitalizes it inside sentences (standing alone, as in "Walmart and Target", when it is also an ordinary word), which drops "Capitalizing", "According" and "New investments", and capitalized runs are split where a sentence ends inside them ("North America. Our Internet address").
  The filer's own names are excluded through its name on the filing's index page, its former names and its units ("Ford Credit", "Apple Pay"); without that, "ASML" was the most frequent name in ASML's own report.
  Common filing vocabulary (353 terms such as "Treadway Commission", "Black-Scholes", "Board of Directors") was derived from names found in at least 15 of the 190 reports that are not SEC company names, keeping the organizations among them (Samsung, Huawei, Airbus, Denso, Bosch).
- 2026-12-09: EDGAR's filing index page names the filer as it was called when it filed (AmerisourceBergen in 2021, Cencora from 2023), which SEC's current company data does not, so it serves self-name exclusion and dated aliases.
- 2026-12-09: Aliases for entity resolution: 88,339 dated names over 20,310 companies (names, 14,328 former names, short forms, acronyms, 4,791 subsidiaries from the sample's lists, tickers).
  Point-in-time candidates behave as intended: "Cencora" has no candidate in 2022 and resolves exactly from August 2023, "AmerisourceBergen" resolves exactly before the rename and as an alias after it, "Facebook" in 2022 resolves to Meta as a former name, and "Xilinx" in 2023 offers both Xilinx and AMD, whose subsidiary list names it after the acquisition.
  Two-letter acronyms are ambiguous ("GM" matches General Mills and Globus Medical as well as General Motors), so the Research model must choose with the passage in view.
  Of 32,760 distinct names in selected passages, 14% have an exact or alias candidate and 14% only a fuzzy one; the rest are products, places and External entities such as Samsung, Foxconn and Airbus, which file nothing with the SEC.
- 2026-12-09: The return-correlation baseline gives each Source, as of 21 sessions before each Event's Day 0, its 20 companies with the highest correlation of daily returns over the 252 sessions before, among Universe companies with at least 200 of those returns: 237,687 Source-dates of 6,390 companies, 4.75 million partner rows, computed in about 4 minutes.
- 2026-12-09: The industry baseline needs no table of its own: a firm's peers on a date are the Universe members with the same SIC three-digit code that day, which the Universe carries per session from the SIC history.
  It is dense: on 1 June 2023 the 5,392 members fall into 254 three-digit groups, with a median of 66 peers per firm (pharmaceutical preparations' group 283 alone has 840 members) and 29 firms without any; four-digit codes give 395 groups and a median of 39 peers.
- 2026-12-09: The extraction task (version 1) reads windows of up to eight consecutive candidate passages and 6,000 characters, so its instructions are sent once per window: the 21,649 selected passages of the sample make 3,657 calls.
  A Link record names its passage, the counterparty as written, its role toward the filer (customer, supplier, competitor) and the attributes of spec 5.1; Unnamed dependencies come out of the same call.
  A record counts only when its quote (at least 12 characters) and the counterparty's name appear in the passage after normalizing whitespace, quote marks and dashes, which drops paraphrased quotes and names the model expands ("Taiwan Semiconductor" for "TSMC").
  Lenders, auditors, underwriters, regulators, acquirers and joint venture partners are excluded in the instructions, because spec 2.2 rules those links out and language models over-extract them.
- 2026-12-09: First run of the extraction task (version 1) with gpt-oss-20b (MXFP4, Ollama 0.40.21, model f38aa0c53da5) on the M3 with 16 GB, three windows: Spirit AeroSystems' passage gave Boeing (largest customer, 65% of revenue) and Airbus (significant, 27%) with verified quotes, and an AMD passage gave Sony Interactive Entertainment as a customer.
  Errors to fix in version 2: the flow of aerostructures came out as "distribution" rather than goods, and Sony's input specificity as "generic" although the passage has none of the words that rule requires, so the instructions must define the flows by example and make unknown the default.
  Skyworks' list of about 30 key customers in one sentence took 22 minutes and came back empty: every record must quote the long sentence, so a list multiplies the output; quotes should be allowed to join fragments with an ellipsis ("Our key customers include ... Apple Inc."), verified fragment by fragment in order.
  The Mac holds the 13 GB model only partly on its GPU (18% of it runs on the CPU), processes prompts at about 70 tokens a second and generates 4-8 tokens a second, and Ollama's default context is 4,096 tokens, so it serves as a functional check only; the sample's 3,657 windows need the in-house GPU.
- 2026-12-09: Extraction task version 2 answers the first run.
  Flows are defined by example: goods are what the Customer uses or builds into its products, including what a contract manufacturer or foundry makes for it (aerostructures, chips, chipmaking equipment), and distribution is resale by a distributor, wholesaler, reseller or retailer.
  Input specificity is judged only from the passage's own words, and the instructions say that most records are unknown.
  Relationships the passage says have ended, or that are only planned or hypothetical, are skipped, because a Link starts at its filing's Knowledge time and an ended relationship would open one.
  A quote may join a list's lead-in and one of its names with an ellipsis ("Our key customers include ... Bose"), verified fragment by fragment in order, which shrinks the output for long lists to a few tokens per name.
  The output schema puts the quote before the attributes, so the model reads them from the evidence it has just copied.
  Each call may generate at most 8,192 tokens; a window whose output reaches the budget is extracted passage by passage, and a single passage that still reaches it fails its report loudly rather than losing records.
- 2026-12-09: Entity resolution (task version 1) resolves each distinct counterparty name of a report once, with the passages that use it (at most three) and the Resolver's candidates described as of the filing: the company's name then, the alias that matched and how (its name, a former name, a short form, an acronym, a listed subsidiary, its ticker, or a similar spelling), its SIC industry then, and its symbol and market capitalization if it was in the Universe in the ten days before the filing.
  Candidates are ranked exact, alias, then fuzzy, listed and larger first, and market capitalizations are rounded to two significant figures, so a recomputed Universe rarely changes a prompt and the cache keeps its answers.
  A name without candidates is an External entity under its normalized name without a call, a name whose candidates the model rejects is one too, and a counterparty that resolves to the filer (one of its own subsidiaries) is a self-link and dropped.
- 2026-12-09: Links are aggregated in two tables: `link_evidence`, one row per Link and report stating it, with the strongest statement of each attribute among the report's passages (the highest revenue share, the strongest Dependency level, specific over generic) and its quotes; and `links`, one row per Validity period.
  A period lasts while each piece of evidence is renewed before it lapses: at the later of both firms' next annual reports read for Links, or after 15 months when a firm has not filed its next report yet; a delisting or merger notice (Form 25 followed by Form 15) ends it, and evidence after it is ignored, so a Link is never inherited through a merger.
  Only reports read for Links count as next reports, so on the development sample a counterparty outside the sample can neither renew a Link nor end it, and a Link that only the sample firm discloses lapses at that firm's next report unless the report repeats it.

## 5. Typing disclosure content (RQ2)

- 2026-12-05: Reported figures at Release come from the press release itself, because 8-K earnings exhibits carry no XBRL financial statements; the 10-Q or 10-K filed weeks later supplies the XBRL facts that check them automatically.
- 2026-12-05: Open question for the Shock card step: a firm can file several Item 2.02 8-Ks for one fiscal period (a preliminary release, then the full one, or a re-furnished presentation).
  The `events` table keeps every one; the fiscal period from the Reported figures will decide which is the first disclosure of the period, as the glossary defines an Earnings Event.
  Resolved on 2026-12-10: every one is an Earnings Event (chapter 3).
- 2026-12-05: The Event date of an 8-K is its cover-page "date of earliest event reported" (`reportDate` in SEC's JSON).
  A report date after the filing date is a filer error and falls back to the acceptance date.

- 2026-12-09: The development sample's disclosures of 2020-2023 are 1,600 filings (765 earnings 8-Ks, 485 material 8-Ks, 350 6-Ks of TSMC, ASML and Magna), fetched as 3,087 documents (740 MB): an 8-K's body and Exhibit 99 press releases, and every text exhibit of a 6-K.
  The keyword screen for 6-K earnings releases (a fiscal period and a results term) passes 167 of 350, including all 59 whose opening announces quarterly results (15 TSMC, 13 ASML, 31 Magna), and rejects TSMC's monthly revenue reports and board resolutions (141 of its 196 6-Ks).
  The screen for CEO and CFO changes (the offices named in the text) passes 322 of the 461 8-Ks whose only material item is 5.02, so 30% of those classification calls are saved before the Research model; both screens' recall is to be measured on the Gold set.
- 2026-12-09: The classification tasks (6-K earnings releases, CEO or CFO changes; version 1) read the start of each document of a disclosure that passed its keyword screen (6,000 characters each, 20,000 in all, an 8-K from its first item, past about 2,700 characters of cover-page boilerplate) and return a decision with the sentence it rests on; a positive decision counts only when that sentence is found in what the model read.
  The screens let through filings that only look like Events: a TSMC 6-K of February 2020 restates the 2019 annual results inside board resolutions that approve the financial statements, so the instructions name such resolutions among the non-releases, and a Broadcom 8-K under Item 5.02 that passed the officer screen appoints a director whose biography mentions his time as a chief executive.
- 2026-12-10: Decision: Reported figures come from the Research model, not from table rules: GAAP diluted EPS and adjusted EPS labeled apart, revenue, and guidance per item and horizon, each with its period and a quote (the table row or sentence) that must appear in the disclosure and contain the value, with EPS and revenue accuracy measured against XBRL.
  A first table rule over the sample's 765 earnings 8-Ks found exactly one GAAP diluted EPS value in 375 (49%), several distinct values in 284 (37%: GAAP and non-GAAP tables, continuing and total operations, quarter and year-to-date columns; NVIDIA labels its GAAP and non-GAAP rows identically, $0.27 and $0.58 in its third quarter of fiscal 2023) and none in 101 (13%), among them 47 releases without any HTML table (Ford's release reads as flowing text).
  Guidance is narrative ("raises outlook for 2022 adjusted FCF to $9.5 billion to $10 billion"), beyond table rules, so rules would have been a second mechanism beside the model.
  XBRL checks the first three quarters, which nearly every firm-year tags in its 10-Qs, and the full year, but only 43 of the sample's 184 fiscal years tag a three-month fourth quarter, so a fourth-quarter release is checked through its full-year figures; TSMC, ASML and Magna tag only annual figures.
  For the same reason SUE's history takes an untagged fourth quarter from its own release's Reported figures, since XBRL alone would leave most histories short of six of eight quarters.
- 2026-12-10: Decision: a Shock card takes three tasks: Reported figures from the tables and outlook paragraphs; Shock statements split and typed in one call per window of the masked narrative, the quote ahead of the fields as in Link extraction; and Novelty in a short call per Event that compares its statements with the Source's earlier statements since and including its previous scheduled release, naming the earlier statement each changed or reiterated one matches.
  Disclosures are long: the sample's earnings 8-Ks carry a median of 22,000 characters of narrative (about 5,500 tokens; 90th percentile 44,000) plus a median of 10,000 in tables, the 6-Ks that pass the earnings screen a median of 37,000 (90th percentile 178,000, as Magna and ASML attach whole interim reports with MD&A), and material 8-Ks a median of 4,000.
  One call per disclosure with the previous disclosure in context would have overflowed a 16,000-token context for most releases and any context for long 6-Ks, and it would have seen only one previous disclosure: Super Micro's full release follows its preliminary by two weeks, and its guidance must be judged against the previous quarter's full release, which the preliminary did not repeat.
  Splitting and typing in separate calls would have cut typing off from the neighboring sentences that Scope often rests on ("due to softer smartphone demand across the industry") and doubled the calls.
- 2026-12-10: Decision: the Reported figures task also decides each Earnings Event disclosure's Release kind (scheduled release, preliminary release or update) from a sentence it quotes; a kind whose quote is not found counts as unscheduled.
  The kind starts Novelty's span, limits the Pre-event moment to scheduled releases (a historical scheduled release is treated as if its date was known in advance, as it is for most firms, and the earnings calendar supplies it live) and gives the preliminary flag.
  A keyword rule on a release's opening ("preliminary", "business update", "provides an update", "expects to report") caught only 25 of the sample's 56 earnings 8-Ks that another follows within 45 days, because Tesla's deliveries, guidance updates and recasts carry none of these words, and it also fired on 25 ordinary releases (Howmet, Hasbro, Walmart, Jabil) that use the phrases in passing.
  Taking the last of a period's filings as the scheduled one would have needed later filings, so it was not point-in-time.

## 6. Propagation (RQ3)

## 7. Forecasting calibrated impact (RQ4)

- 2026-12-05: With Events from 2017 and at least three training years, walk-forward testing starts in 2020, so the COVID crash and the 2022 drawdown are both out-of-sample years for calibration.
- 2026-12-08: Adaptive conformal inference uses the dynamically tuned form of Gibbs and Candès (2024): experts with step sizes 0.001 to 0.128 run in parallel and are weighted by their recent pinball loss, with the paper's settings for intervals of 500 forecasts.
  The first spec fixed one step size on the development sample before the freeze, which would have required joining outcomes to Events before the Pre-registration tag.
  Decaying step sizes (Angelopoulos, Barber and Bates 2024) were rejected because they settle on a stable distribution and react slowly to regime shifts.
- 2026-12-09: Baseline range half-life: the QLIKE loss of next-day variance forecasts (Patton 2011) on the development sample's days without Events, 2021-2023, is lowest at 20 sessions (-6.678), against -6.665 at 10, -6.677 at 30, -6.655 at 60 and -6.617 at 120; the curve is flat between 15 and 30.
  The volatility starts from the adjusted exponential average, so a stock's first estimates average the returns it has, and needs 60 returns.
- 2026-12-09: Baseline ranges over 2017-2026 for the whole Universe (12.0 million company-days without Events in the window): the 80% one-day range covers 79.9% and the 95% range 94.9%, and the five-day ranges 79.9% and 94.9%.
  By year the 80% one-day coverage stays between 78.2% (2021) and 81.9% (2019), 80.5% in 2020 and 79.4% in 2022, and by size tercile between 79.8% and 80.2%, because each month's multipliers come from the previous 12 months per size tercile.
  The multipliers average 1.09 (80%) and 1.96 (95%) times the horizon's volatility: below the normal 1.28 and close to the normal 1.96, the fat-tailed shape of daily returns, which a normal model would have missed in both directions.
  The whole computation over 15.6 million company-days takes 11 seconds.

## 8. Lookahead and robustness

- 2026-12-09: Deviation record: an exploratory check of Baseline range coverage also printed the coverage on windows that contain the company's own Events (65.8% for the 80% one-day range, 82.7% for the 95% range), which is an aggregate of Source reaction magnitudes before the Pre-registration tag.
  It joins no content, Link or Target information, it was not used for any decision, and the code that produced it was not kept; the Pre-registration should mention it.
- 2026-12-05: gpt-oss-20b and gpt-oss-120b have a June 2024 training cutoff and Gemma 3 an August 2024 cutoff, so the Final holdout starts in November 2024 and holds about two years of lookahead-free Events by the end of 2026.
- 2026-12-10: Decision: Masking takes the Source's names and tickers from its dated aliases and its brand and product-line names from a Research model task that lists them from the opening of the business description of each of its annual reports, each name quoted and verified and used from the report's Knowledge time.
  Trademark signs were the free alternative: 35 of the 48 sample firms mark some terms in their 2022 releases or annual report (Clorox, P&G, Mattel, NVIDIA, AMD, Intel and Target mark their brands well), but 13 mark nothing, among them Tesla, Ford, GM, Boeing, Hasbro and Spirit, so "Model Y", "F-150" and "737 MAX" would have stayed visible, and about one marked term in five or six is another firm's (Microsoft in AMD's filings) or a standard or index (Bluetooth, Android, S&P 500), which would mask counterparties or ordinary words.
  Products launched between annual reports stay visible until the next report lists them; the measured re-identification rate will show whether marks in the disclosure itself should be added.
- 2026-12-10: Masking without brands, measured on six 2022 releases: names and tickers alone gave Ford's 51,000-character release 20 masks and left "Ford" visible throughout, because its alias is "ford motor" and "Motor" is not a generic last word that short forms drop; Walgreens Boots Alliance had the same gap.
  A multi-word name now also masks its first word unless the text writes that word in lower case, which marks it as an ordinary word, so Ford's release gets 146 masks ("Ford+", "Ford Pro"), Walgreens' 46 ("AllianceRx Walgreens Prime", "Walgreens Health"), while "General" in General Motors' text stays, since GM writes "general and administrative".
  One-word subsidiary names from Exhibit 21 include brands (Cruise, Aetna, Caremark, Brita, Boots, Altera) but also places and ordinary words (China, Canada, Domestic, Credentials): places and filing vocabulary are never masked, and a one-word subsidiary name is masked only when the text never writes it in lower case.
  Every symbol after an exchange's name is masked, because a home-market code names a company as surely as its ticker ("TWSE: 2330" is TSMC), and so are web and e-mail addresses ("investor.tesla.com").
  A release takes 0.01-0.1 seconds to mask once the aliases are loaded (0.5 seconds).
  The brand task reads the first 16,000 characters of the business description: a 10-K's Item 1 or a 20-F's Item 4, otherwise from the first heading that is a whole business heading ("Our Products", "4. Our Business & Strategy"; table-of-contents rows such as "Our Products | 17" do not count); 6 of the sample's 190 reports have no such heading (GE in every year, Intel's 2020 10-K and Magna's 2022 40-F) and are read from their start.

## 9. The system

- 2026-12-05: Course components: the mobile app is the Smart Mobile Applications project, context-aware delivery the Ambient Intelligence project, and the Predictive track with calibration the Applied Machine Learning project (spec 1.3).
- 2026-12-05: Compute facts checked: free hosted model tiers are far too small (about 20 requests a day on Gemini's free tier, 200,000 tokens a day for gpt-oss-120b on Groq's); gpt-oss-20b runs at about 8 tokens per second on an Apple M3 with 16 GB (Ollama, August 2026); Kaggle offers about 30 free GPU-hours a week on two T4s.
  The whole language-model workload is about 1 billion input tokens, a few days on one low-end GPU.
- 2026-12-09: The Mac is no fallback for the Research model: gpt-oss-20b (13 GB) under Ollama on the 16 GB M3 wired about 13 GB of memory, left about 60 MB free and stalled the window server until a forced restart; free disk rose from 16 to 43 GB after the restart, the trace of swap files.
- 2026-12-09: The in-house GPU machine, checked read-only: two RTX 3090s (24 GB each, Ampere, compute capability 8.6, joined over PCIe without NVLink), a 12-core Ryzen 9 9900X, 60 GB of memory and 183 GB free on its system disk.
  It is shared: during the check other users' model servers held 15 and 11 GB of the two GPUs, and another user's vLLM had failed to start for lack of GPU memory two days before, so every run needs one GPU arranged in advance.
  vLLM documents batch invariance for compute capability 8.0 and up with gpt-oss-20b among its tested models (documentation of 1 December 2026), and serves gpt-oss on Ampere with its Triton attention backend and Marlin MXFP4 kernels, so the batch-invariant mode of ADR-0017 is available on this hardware.
  gpt-oss-120b (about 61 GB of weights) fits neither one GPU nor both together, so the comparison of ADR-0011 is between gpt-oss-20b and Gemma 3.
- 2026-12-09: Decision: the Mac is no longer a fallback host (ADR-0017, ADR-0019, ADR-0021); the Research models run only on the in-house GPU machine, live filings accepted while it is unavailable wait for it and miss the 15-minute target, and the Mac serves development only, so the system cannot freeze it again.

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

- Delisted operating companies with recovered prices, 2016-2026: 2,519 of 2,624 (96.0%), by year 93-98% (`delisting_coverage` table).
- Prices: 22.9 million raw bars, 11,349 securities (10,643 equity, 354 funds, 352 notes), 10,243 companies with equity, 16.4 million daily total returns.
- Universe size: 4,611 (June 2016) to 5,392 (June 2023) companies a day, 5,074 on 7 December 2026; without market capitalization on 1 June 2023: 257.
- Baseline range coverage 2017-2026 on days without Events: 79.9% (80% range) and 94.9% (95% range), one and five days.
- Development sample annual reports 2020-2023: 190; sectioned at item headings: 166 of 178 10-Ks, 4 of 8 20-Fs.
- Passages in kept sections: 137,623 (70 million characters); selected by the lexical filter: 21,649 (15.7%, 25.1% of characters) in 3,657 extraction windows; cross-mention recall proxy 89.6%.
