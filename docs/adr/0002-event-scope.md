# Event scope: SEC-filed Earnings Events and item-defined Material Events, in daily windows

Events come only from SEC filings.
Every 8-K containing Item 2.02 is an Earnings Event, and so is every 6-K that releases new results for a completed period, monthly figures included, or new guidance; an 8-K's other items are part of its content.
A firm can therefore have several Earnings Events in one fiscal period, each flagged by kind as the scheduled release, a preliminary release or an update, and Novelty against the Source's earlier statements discounts what an earlier one already said.
Foreign private issuers' 6-K releases are included because otherwise foreign supply-chain hubs, such as TSMC and ASML, never act as Sources.
A 6-K has no items, so its content decides: re-furnished results, board resolutions approving statements already released, presentations of results already released and notices carry nothing new and are not Events, while an 8-K filer marks a results disclosure itself by choosing Item 2.02.
A Material Event is an 8-K reporting an occurrence that is material by definition: bankruptcy or receivership (Item 1.03), a material cybersecurity incident (1.05), exit or disposal costs (2.05), a material impairment (2.06), non-reliance on previously issued financial statements (4.02), or the departure or appointment of the CEO or CFO (5.02).
A Material Event's Day 0 is derived from the filer-stated Event date rather than the filing date, because most price discovery precedes the filing (Ben-Rephael, Da, Easton and Israelsen 2021; Callen, Kaniel and Segal), and its Filing lag is a model input because negative news is filed later.
Earnings Events whose Event date is one to four trading days before acceptance, within the Form 8-K deadline, were released before they were filed and are timed the same way, while later Event dates are filer errors and fall back to acceptance.
An earnings 8-K's Event date is the release date its Item 2.02 or its press release states, because its cover gives the date of the earliest event it reports, which is usually another item's when the results come with an agreement, an officer change or a shareholder vote; the cover date stands in only where the text states none and the 8-K reports nothing besides its results, Regulation FD material and exhibits.
Reactions are measured in daily Announcement windows.
A Source's disclosures whose Announcement windows overlap form one Event, an Earnings Event if any of them is one, so that no reaction is counted twice and no disclosure's content is dropped.

## Considered Options

- Only the first disclosure of each fiscal period's results, as first specified: rejected on 10 December 2026.
  Item 2.02 covers any release of a completed period's results "including any update", so Tesla's quarterly delivery reports would have left none of its earnings releases an Event, and Super Micro's preliminary releases would have dropped the full releases that carry its guidance; the rule also needed each filing's fiscal period, one more point of failure.
  In the development sample, 56 of 765 earnings 8-Ks (7%) follow the same firm's previous one within 45 days.
- Merging only disclosures that share a Day 0, or flagging overlapping Events instead of merging them: rejected on 10 December 2026, because a reaction day would still count in two Events with different content (a Tuesday earnings release inside the Monday-to-Thursday window of an officer change dated Monday and filed Thursday), and flagged Events would have to be dropped from estimation.
- 6-K Earnings Events limited to a completed fiscal period's results: rejected on 10 December 2026, because it left out TSMC's monthly revenue reports (12 a year) and Chinese carmakers' monthly deliveries while Tesla's quarterly deliveries under Item 2.02 are Events.
- An earnings 8-K's cover date as its Event date, as first specified: revised on 16 December 2026.
  It timed 10.7% of earnings 8-Ks from before acceptance, but 9,341 of those 23,030 also report another item, and in a random sample three in four of those were released on the day they were filed, such as AMD's first-quarter 2022 results, dated by a credit agreement four days older.
  Acceptance timing for every earnings 8-K that reports another item, read from SEC's metadata alone, was rejected for the corpus because it would miss the other quarter, which the text recovers, such as Intel's preliminary results released with its new chief executive on 13 January 2021 and filed the next day; it remains the rule of the table of all filers' Event filings, which has no documents.
- Only scheduled releases: rejected because it drops preliminary releases, such as NVIDIA's August 2022 revenue of $6.70 billion against an outlook of $8.10 billion.
- Earnings only: rejected because it drops the canonical contagion cases (bankruptcies, restatements) and the firm-specific negative controls (CEO changes), which item-defined Material Events bring back without a materiality classifier.
- Classifying materiality across all candidate items (1.01, 1.02, 7.01, 8.01 and 6-K material events): deferred by [ADR-0022](0022-lean-scope.md); these items are frequent and mostly routine, so they need a classifier, a Gold set component and many times the language-model compute.
- Narrow intraday windows: deferred by ADR-0022; Alpaca's free minute bars and quotes make them possible later, but they add onset detection, Priced-window rules and an Early reaction moment.
- Non-SEC news, earnings call transcripts and analyst consensus as Events: excluded for licensing reasons and stated as limitations.
- Insider trades, activist stakes and securities offerings as Sources: excluded because they are firm-specific with no economic channel to linked firms.

## Consequences

At-release forecasts are evaluated only on Events with a Filing lag of zero, because for the others the market could react before the filing's content was available.
Daily windows cannot separate an Event from other same-day news or from linked firms' Events on the same day, so Targets with their own Event in the window are excluded from Transfer estimation and flagged, and a robustness run also removes Targets with their own news in the window: their own filings for every Event, and headlines from 29 April 2026 ([ADR-0026](0026-headlines-and-own-news.md)).
