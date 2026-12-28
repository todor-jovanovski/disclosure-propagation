# Smart Mobile Applications: the Disclosure Propagation app

Status: in progress; the first course component to be delivered.
This component is part of the thesis system ([spec 1.3](../spec.md#13-course-components)); this document describes it on its own, and the course presentation and demo are built from it.

## Problem

An individual investor holding US stocks cannot see how disclosures by other companies, such as a key customer's earnings or a supplier's bankruptcy, reach their holdings, nor how large their portfolio's plausible moves are in the coming days.

## What the app does

Four tabs, each of which answers one question in a sentence before it shows anything else, with the updates behind a bell and the settings behind a gear.

| Tab | The question it answers |
|---|---|
| Today | How far may my portfolio move by the next close? |
| This week | Which releases that matter to me come in the next five sessions? |
| Exposure | Which companies I do not hold can still move my portfolio? |
| Record | How often have the ranges the app showed held? |

- Today: the answer in the portfolio's own money, the next close or five sessions to choose from, the value of today's holdings over past closes with the ranges fanning out over the next sessions, and each holding and watched company with its range on one scale and its next release.
- This week: the coming sessions shaded by how many releases fall on each, and per day the releases of the held and watched companies, of the companies linked to them and of those that move with them, with Implied moves as context.
- Exposure: the companies outside the portfolio ranked by how much of its daily range their Links let them move, with the holdings they reach and in which role, and once forecasts exist, what the releases still playing out elsewhere are expected to add, by Channel.
- Record: how often the past year's ranges held against what they promise, over time, by size, role, market regime and class, and how many live forecasts were written down before their outcome.
- Event: what the disclosure says in one sentence, what it may do to the user's holdings, its statements weighed by Channel and quoted as filed, Reported figures beside the consensus, guidance, the forecasts at each Forecast moment with what moves them and, once known, how they came out, the linked companies as a one-hop graph and as rows, and the Event's timeline with its filings on EDGAR.
- Company: its range in one sentence, the price over past closes with the range fan, its next release with consensus and Implied move, its customers, suppliers and competitors as a one-hop graph and by role, each opening the quotes of the filings that state it, Unnamed dependencies, past Events, the companies that move with it as a dashed graph, and headlines.
- Holdings entry (tickers and share counts) and a watchlist.
- Notifications on relevant disclosures, routed through the Ambient Intelligence component, an inbox of what it decided and why, and an offline cache of the last state.
- Replay: every screen as of a past moment, showing only what was known then.

## What makes it smart

- Language models on the server type each disclosure and connect it to the holdings through evidence-backed company links.
- Forecasts are calibrated two-sided ranges with a visible track record, not point predictions.
- Updates are ranked by their Urgency for this user's holdings.

## Boundaries

- Code: `apps/mobile/` (Expo, TypeScript, iOS and Android), using the generated API client in `packages/shared/`.
- Input: the thesis API, which the app only reads apart from saving the holdings; no research logic runs on the phone.

## Deliverables

- A document (Word and PDF) and a presentation with speaker notes, built from this file by scripts beside them in the author's `data/courses/`, with marked places for the results that wait for the models' run.
- A live demo on a local build.
- The demo script below.

## Demo script

The demo replays May 2022 from the real data, so every screen shows only what was known at the replayed moment.
Times are typed on the phone's clock; those below are Central European Summer Time.

1. On the Mac, publish and serve: `uv run disprop api publish`, then `uv run disprop api serve --host 0.0.0.0`.
2. Pair the phone: `uv run disprop api pair --address http://<the Mac's address>:8000` prints a link; opening it on the phone shows the Connect screen.
3. Enter holdings (Today, Edit): 10 AAPL, 5 MSFT and 20 NVDA, and watch AMD.
4. In Settings, Replay, go to `2022-05-23 14:00`: Today says how far the portfolio moves four days in five, shows its value at the close of 20 May over the past year with the ranges fanning out, and each holding's range and next Earnings Event, estimated; dragging a finger along the chart reads past values.
5. Open This week: NVIDIA's release is expected on Wednesday 25 May, that day shaded among the week's sessions, with the portfolio's 5-day range.
6. Open NVDA: its range in a sentence, its price with the range fan, its past Events and the graph of the companies whose returns move with it, drawn dashed and labelled as a correlation rather than a company link; then Record: how often such ranges held over the year to then.
7. Replay as of `2022-05-26 08:00`: the notification of NVIDIA's release arrives; tapping it opens the Event, and its disclosure opens the 8-K on EDGAR.
8. Once the model steps have run and `uv run disprop api publish` has published their tables: NVIDIA's release shows its Shock card with its quotes as filed, its Reported figures and the companies linked to NVIDIA with their ranges; on NVDA, a Link opens the quote of the filing that states it, This week lists the releases of the companies linked to the holdings, and Exposure ranks the companies that can reach them.

## Status

- [x] TypeScript workspace (pnpm), API skeleton with the device token, and the client generated from its OpenAPI schema
- [x] Publishing the serving database (`uv run disprop api publish`), with its Run manifest
- [x] API endpoints for holdings, companies, Events, the portfolio, the calendar and updates, answering as of a moment, with leakage tests
- [x] Links, Unnamed dependencies, Shock cards, Reported figures, Targets and the linked calendar in the API and the app, built ahead of the model steps' run: published empty from the steps' schemas until then, checked on a stand-in store
- [x] Exposure, the Track record, consensus, Implied moves and the forecasts with their drivers in the API: the Track record on the Baseline ranges until the forecasts exist, the others published empty until their steps run
- [x] App shell: tabs and stacks (Expo Router), the generated client, the connection with its device token in the secure store, the "as of" replay setting, and the offline cache (TanStack Query persisted to SQLite)
- [x] Screens: Today, This week, Exposure, Record, company, Event, holdings entry, updates and settings
- [x] Design, redone as a whole in December 2026: every screen led by a sentence that answers its question, one card language, a palette for ranges, relations and Event classes in light and dark, quotes from filings in a serif of their own, company monograms, range bars on one scale per screen, price and portfolio charts with the ranges as a fan (Skia), and the one-hop graph
- [x] Every screen checked on the simulator before the models' run, on the real data and on a stand-in store with Links and a Shock card typed by hand from real filings, each quote checked against its filing, and with made-up forecasts for the screens that wait for them
- [x] Headlines, a Context feed: each company's latest on Stock detail and the Source's around its Announcement window on Event detail, as known at the moment, each opening the article; from Alpaca's fiscal.ai news since 29 April 2026, refreshed by the live loop every half hour ([ADR-0026](../adr/0026-headlines-and-own-news.md))
- [x] Notifications: the updates feed, checked in the foreground and by a background task, passes each update to the Ambient Intelligence component ([its document](ambient-intelligence.md)), which delivers it as a local notification, in the Digest or on the widget; a tap opens the Event
- [x] Remote push through Expo's service, built ([ADR-0025](../adr/0025-live-filings-and-silent-push.md)): the live loop wakes registered devices with silent pushes, and the app registers its push token on every launch and checks for updates when a push wakes it
- [ ] Remote push running: an Expo project (`eas init`) and its push credentials, the paid Apple Developer Program for iOS, and a Firebase project for Android
- [x] Demo script, replaying the real data of May 2022
- [x] Document and presentation, but for the results
- [x] Local iOS build run on the simulator against the real data
- [x] Local Android build run on a phone against the real data, over USB
