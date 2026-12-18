# Live filings carry on from the last snapshot through EDGAR's index pages, and silent pushes wake the app

The filings table ends at the last bulk submissions file that passed its checks (spec 3.3), so the live pipeline keeps a table of its own, `live_filings`, one partition per filing date from that snapshot's date on.
While a date is open, EDGAR's Latest Filings feed, polled every 30 seconds for 8-Ks and 6-Ks, says which filings to read.
Every filing it lists is kept in a table of its own, `feed_listings`, with when the system first saw it there, and its index page is read, again each cycle until EDGAR has posted it, so a page posted late is read as soon as it appears, however far down the feed its filing has moved; each poll also reads back past the filings it listed in the last 15 minutes, so a filing EDGAR lists late, below newer ones, is not passed over.
Once EDGAR publishes the date's daily index, about 22:00 Eastern, the index lists every filing of the forms the project uses, and the date is closed, so its partition is final.
A date without a daily index, a weekend or a holiday, is closed once a later date has one.
Every row is what the filing's index page states, the record the snapshot checks already rest on, so no row depends on the feed or on the bulk file, and a filing the daily index does not list is not counted, as in the filings table.
The same `event_filings` step reads the filings table and the live filings after it, and the same publish builds the serving database, so the live product serves exactly what the research computes (ADR-0017).
Each row also records when the system first read its index page and whether the feed listed it or only the daily index did, and the listings when the feed first did, which measure the live system's latency, how late EDGAR posts index pages, and the filings the feed missed.

After each publish that adds a filing, the live loop (`disprop live run`) asks the API's own `updates` function for the user's updates of the past day and, if a push has not announced one of them yet, sends every registered device a silent push through Expo's push service.
A push carries no content, only when it was sent: it wakes the app, which checks the updates feed and decides on the device how each update reaches the user (ADR-0024), so Expo, Apple and Google learn only when one was sent.
On iOS it is a background notification at Apple's low priority, on Android a high-priority data message.
Pushes go at least 20 minutes apart, within Apple's advice of two or three background notifications an hour; updates that arrive in between go with the next push, and so do those of a push Expo refused for every device.
The app registers its Expo push token with the API on every launch, receipts are checked a quarter of an hour after sending, and a token that no longer reaches its app is forgotten.
Once a night, between 01:00 Eastern, when the last session's daily bars are final, and 06:00, when EDGAR opens, starting by 05:00, the loop fetches those bars, rebuilds the price tables the serving database reads and publishes; the refresh holds up the polls for about half an hour, so a night it missed, as while the machine was down, waits for the next.

## Considered Options

- A separate live store that the API joins at query time: a few seconds faster, but a second path from filings to Events, which ADR-0017 rules out.
- The feed's own fields as the record: they agreed with the index pages to the second where checked, but the bulk file once agreed too until a build was wrong; the index page is the one record every check uses.
- Waiting for SEC's next good bulk file: its builds failed the checks on 11, 12, 15 and 16 December 2026, so the filings table would lag by days.
- A visible push from the server for updates of Urgency 0.5 or more, which always notify whatever the context: more reliable than a background notification, but a second delivery path; it waits until the logged latency shows that urgent updates arrive late.
- Apple's push service directly with the author's own key, and Firebase directly for Android: no third party sees when pushes go, but two integrations and no receipts; silent pushes carry nothing, so Expo learns only their timing.
- Refetching every symbol's whole price history every night: about as long, since each Alpaca request names one validity date either way (about half an hour within the free limit), but 22.9 million bars where the nightly run, asking only for the sessions after each query's latest bar, moves some 25,000.

## Consequences

The app's build enables remote notifications and the Time Sensitive entitlement, so iOS builds need the paid Apple Developer Program; the author chose it on 16 December 2026 for the field study (ADR-0024).
A development build for a free Personal Team (`DISPROP_IOS_FREE_TEAM`) leaves both out, under a bundle identifier of its own, for running the app on an iPhone without the paid program.
The app needs an Expo project, set by `eas init`, before it can get a push token; until then, and wherever a push is lost, it checks when the user opens it and when iOS runs its background check, and each decision logs which of these, or a push, made the app check.
Apple does not guarantee background notifications and delivers none to an app the user has force-quit, so the field study's protocol keeps the app in the app switcher, and the latency from acceptance to decision is reported.
6-K releases become updates only once the Research model classifies them, so foreign issuers' releases wait for the GPU machine, as spec 15 says; 8-K releases need no model.
The loop runs where the API does, on the GPU machine under a process manager (ADR-0021), and reports its latest poll, push and failure in the API's status, with why the latest push reached no device if it did.
