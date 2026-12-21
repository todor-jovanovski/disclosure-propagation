---
status: accepted
---

# Headlines come from fiscal.ai since April 2026, and the news-day robustness run reads each firm's own filings

In November 2026 Alpaca replaced Benzinga with fiscal.ai as the source of its news API and removed Benzinga's whole archive with it: the earliest article the API returns is of 29 April 2026, and asking for any earlier day returns nothing (checked on 21 December 2026; Alpaca's head of market data confirmed the switch on its forum, citing a licensing issue).
[ADR-0003](0003-data-sources.md) planned Benzinga headlines from 2015, both as a Context feed in the app and for the robustness run that removes Targets with their own news on Day 0; neither can use them now.

Headlines stay a Context feed, from Alpaca's fiscal.ai news since 29 April 2026: the app shows each company's latest headlines and, on an Event, the Source's headlines from the close before its Announcement window through the window's close, as known at the moment.
Each article names one symbol, of any market and without its exchange, so a headline counts for a company only if its symbol was one of the company's tickers when it was published and its headline or summary names the company by a name, short form or first word known then; on 4 November 2026, 123 of the 1,620 articles tagged with a US company's symbol were about another market's company of that symbol.
The live loop fetches new headlines every half hour, since fiscal.ai publishes in batches at about :01 and :31 past the hour.

The robustness run against same-day news has two versions, each removing pairs whose firm, Target or control, had news of its own in the Source's Announcement window:
- Own filings, for every Event: an 8-K or 6-K of any item, not only an Event's, that the market could first react to inside the window. Firms put their own news (results, guidance, agreements, Regulation FD releases) in such filings, which the project already holds completely and point in time.
- Own headlines, only for windows that start once the headlines do: a headline about the firm published inside the window; for earlier windows whether a firm had one is unknown, not false.

## Considered Options

- Benzinga's history through Interactive Brokers (about $35 a month, two years of history): paid, and two years cannot cover 2017 to 2024.
- FNSPID (Dong, Fan and Wang 2024), a free collection of 15.7 million news records for S&P 500 firms through 2023 from Nasdaq's site: it ends before the Final holdout, covers mostly large firms, dates many records only by day, and is licensed for non-commercial use only, so a robustness run on it would cover an uneven subsample with timing too coarse for windows that start at a close.
- GDELT through BigQuery: organization names without tickers, needing entity resolution of every article, and a Google Cloud account.
- Waiting for Alpaca's relaunch of its market data, announced for February or March 2027 with additional news feeds: their history and price are unknown, and the provider interface lets such a feed replace fiscal.ai without touching research code.

## Consequences

- ADR-0003's Benzinga headlines are superseded: the app shows headlines from 29 April 2026, so a replay of the development sample's 2021-2023 Events shows none.
- The own-filings version covers every Event and catches the news firms file themselves, but not news reported about a firm by others; the own-headlines version covers only the last months of the Final holdout.
- Event pairs carry both flags (`own_filing`, `own_headline`), computed without returns before the Pre-registration, beside the flag for a firm's own Event in the window (`own_event`), which Transfer estimation already excludes.
