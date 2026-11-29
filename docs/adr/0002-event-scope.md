# Event scope: SEC-filed Earnings Events and Material Events

Events come only from SEC filings, including foreign private issuers' Form 6-K.
An Earnings Event is the first 8-K Item 2.02 or 6-K disclosure of a fiscal period's results, flagged as scheduled or preliminary; any 8-K containing Item 2.02 is an Earnings Event and its other items are part of its content.
A Material Event is an unscheduled 8-K or 6-K whose content is classified as material; its Day 0 is derived from the filer-stated Event date rather than the filing date, because most price discovery precedes the filing (Ben-Rephael, Da, Easton and Israelsen 2021; Callen, Kaniel and Segal), and its Filing lag is a model input because negative news is filed later.
Reactions are measured in narrow intraday windows where the stock trades enough to price the window, with daily windows as the fallback and as a robustness check.

## Considered Options

- Earnings only: rejected because it drops the canonical contagion cases (bankruptcies, restatements) and the firm-specific event classes that act as negative controls.
- Daily prices only: rejected because narrow windows isolate an Event from same-day news and resolve same-day clustering of linked firms' Events, the two largest identification threats.
- Non-SEC news, earnings call transcripts and analyst consensus: excluded for licensing reasons and stated as limitations.
- Insider trades, activist stakes and securities offerings as Sources: excluded because they are firm-specific with no economic channel to linked firms.

## Consequences

At-release forecasts are evaluated only on Earnings Events and Material Events with a Filing lag of zero.
News about Targets that is not filed with the SEC remains unmodeled noise, mitigated by industry-by-date controls and by excluding Targets with their own Event inside the window.
