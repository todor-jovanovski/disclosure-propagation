# Event scope: SEC-filed Earnings Events and item-defined Material Events, in daily windows

Events come only from SEC filings.
An Earnings Event is the first 8-K Item 2.02 or 6-K disclosure of a fiscal period's results, flagged as scheduled or preliminary; any 8-K containing Item 2.02 is an Earnings Event and its other items are part of its content.
Foreign private issuers' 6-K earnings releases are included because otherwise foreign supply-chain hubs, such as TSMC and ASML, never act as Sources.
A Material Event is an 8-K reporting an occurrence that is material by definition: bankruptcy or receivership (Item 1.03), a material cybersecurity incident (1.05), exit or disposal costs (2.05), a material impairment (2.06), non-reliance on previously issued financial statements (4.02), or the departure or appointment of the CEO or CFO (5.02).
A Material Event's Day 0 is derived from the filer-stated Event date rather than the filing date, because most price discovery precedes the filing (Ben-Rephael, Da, Easton and Israelsen 2021; Callen, Kaniel and Segal), and its Filing lag is a model input because negative news is filed later.
Earnings Events whose Event date is one to four trading days before acceptance, within the Form 8-K deadline, were released before they were filed and are timed the same way; this applies to about 11% of them, while later Event dates are filer errors and fall back to acceptance.
Reactions are measured in daily Announcement windows.

## Considered Options

- Earnings only: rejected because it drops the canonical contagion cases (bankruptcies, restatements) and the firm-specific negative controls (CEO changes), which item-defined Material Events bring back without a materiality classifier.
- Classifying materiality across all candidate items (1.01, 1.02, 7.01, 8.01 and 6-K material events): deferred by [ADR-0022](0022-lean-scope.md); these items are frequent and mostly routine, so they need a classifier, a Gold set component and many times the language-model compute.
- Narrow intraday windows: deferred by ADR-0022; Alpaca's free minute bars and quotes make them possible later, but they add onset detection, Priced-window rules and an Early reaction moment.
- Non-SEC news, earnings call transcripts and analyst consensus as Events: excluded for licensing reasons and stated as limitations.
- Insider trades, activist stakes and securities offerings as Sources: excluded because they are firm-specific with no economic channel to linked firms.

## Consequences

At-release forecasts are evaluated only on Events with a Filing lag of zero, because for the others the market could react before the filing's content was available.
Daily windows cannot separate an Event from other same-day news or from linked firms' Events on the same day, so Targets with their own Event in the window are excluded from Transfer estimation and flagged, and a robustness run also removes Targets with their own news headlines on Day 0.
