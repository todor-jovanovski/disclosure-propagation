# Smart Mobile Applications: the Disclosure Propagation app

Status: in progress; the first course component to be delivered.
This component is part of the thesis system ([spec 1.3](../spec.md#13-course-components)); this document describes it on its own, and the course presentation and demo are built from it.

## Problem

An individual investor holding US stocks cannot see how disclosures by other companies, such as a key customer's earnings or a supplier's bankruptcy, reach their holdings, nor how large their portfolio's plausible moves are in the coming days.

## What the app does

- Holdings entry (tickers and share counts) and a watchlist.
- Portfolio: the value of today's holdings over past closes with the portfolio's ranges fanning out over the next sessions, each holding's share, Baseline range and next relevant Event.
- This week: the Network event calendar as a strip of the coming sessions: the Earnings Events of the held and watched companies, of the companies linked to them and of those that move with them, with Implied moves as context.
- Event detail: the Event's timeline from its date through its filings to Day 0, the Shock card with its statements by Channel and their quotes as filed, Reported figures and guidance (next to consensus once a feed exists), the linked companies with their ranges and the filing evidence behind each Link, and the one-hop graph.
- Stock detail: the price over past closes with the company's ranges fanning out, customers, suppliers and competitors as a one-hop graph and by role, each opening the quotes of the filings that state it, Unnamed dependencies, recent Events at linked companies, the companies that move with it as a dashed graph, headlines and the Track record.
- Exposure: Hidden exposure through firms the user does not hold.
- Notifications on relevant disclosures, routed through the Ambient Intelligence component, and an offline cache of the last state.

## What makes it smart

- Language models on the server type each disclosure and connect it to the holdings through evidence-backed company links.
- Forecasts are calibrated two-sided ranges with a visible track record, not point predictions.
- Updates are ranked by their Urgency for this user's holdings.

## Boundaries

- Code: `apps/mobile/` (Expo, TypeScript, iOS and Android), using the generated API client in `packages/shared/`.
- Input: the thesis API, which the app only reads apart from saving the holdings; no research logic runs on the phone.

## Deliverables

- A presentation and document built from this file, and a live demo on a local build.
- The demo script below.

## Demo script

The demo replays May 2022 from the real data, so every screen shows only what was known at the replayed moment.
Times are typed on the phone's clock; those below are Central European Summer Time.

1. On the Mac, publish and serve: `uv run disprop api publish`, then `uv run disprop api serve --host 0.0.0.0`.
2. Pair the phone: `uv run disprop api pair --address http://<the Mac's address>:8000` prints a link; opening it on the phone shows the Connect screen.
3. Enter holdings (Portfolio, Edit): 10 AAPL, 5 MSFT and 20 NVDA, and watch AMD.
4. In Settings, replay as of `2022-05-23 14:00`: the Portfolio shows the value at the close of 20 May over the past year, the portfolio's Baseline ranges fanning out over the next one and five sessions, and each holding's range and next Earnings Event, estimated; dragging a finger along the chart reads past values.
5. Open This week: NVIDIA's release is expected on Wednesday 25 May, marked on the strip of the week's sessions, with the portfolio's 5-day range.
6. Open NVDA: its price with its ranges, its recent Events and the graph of the companies whose returns move with it, drawn dashed and labelled as a correlation rather than a company link.
7. Replay as of `2022-05-26 08:00`: the notification of NVIDIA's release arrives; tapping it opens the Event, and its disclosure opens the 8-K on EDGAR.
8. Once the model steps have run and `uv run disprop api publish` has published their tables: NVIDIA's release shows its Shock card with its quotes as filed, its Reported figures and the companies linked to NVIDIA with their ranges; on NVDA, a Link opens the quote of the filing that states it, and This week lists the releases of the companies linked to the holdings.

## Status

- [x] TypeScript workspace (pnpm), API skeleton with the device token, and the client generated from its OpenAPI schema
- [x] Publishing the serving database (`uv run disprop api publish`), with its Run manifest
- [x] API endpoints for holdings, companies, Events, the portfolio, the calendar and updates, answering as of a moment, with leakage tests
- [x] Links, Unnamed dependencies, Shock cards, Reported figures, Targets and the linked calendar in the API and the app, built ahead of the model steps' run: published empty from the steps' schemas until then, checked on a stand-in store
- [ ] Exposure, once the Predictive track exists (phase 10)
- [x] App shell: tabs and stacks (Expo Router), the generated client, the connection with its device token in the secure store, the "as of" replay setting, and the offline cache (TanStack Query persisted to SQLite)
- [x] Screens: Portfolio, holdings entry, This week, Stock detail, Event detail and Settings
- [x] Design: a palette for ranges, relations and Event classes in light and dark, company monograms, range gauges on one scale per screen, price and portfolio charts with the ranges as a fan (Skia), the week as a strip of sessions, the Event as a timeline, the moves-with graph, and the app icon
- [ ] Exposure and Track record screens, once forecasts exist
- [x] Headlines, a Context feed: each company's latest on Stock detail and the Source's around its Announcement window on Event detail, as known at the moment, each opening the article; from Alpaca's fiscal.ai news since 29 April 2026, refreshed by the live loop every half hour ([ADR-0026](../adr/0026-headlines-and-own-news.md))
- [x] Notifications: the updates feed, checked in the foreground and by a background task, passes each update to the Ambient Intelligence component ([its document](ambient-intelligence.md)), which delivers it as a local notification, in the Digest or on the widget; a tap opens the Event
- [x] Remote push through Expo's service, built ([ADR-0025](../adr/0025-live-filings-and-silent-push.md)): the live loop wakes registered devices with silent pushes, and the app registers its push token on every launch and checks for updates when a push wakes it
- [ ] Remote push running: an Expo project (`eas init`) and its push credentials, the paid Apple Developer Program for iOS, and a Firebase project for Android
- [x] Demo script, replaying the real data of May 2022
- [x] Local iOS build run on the simulator against the real data
- [x] Local Android build run on a phone against the real data, over USB
