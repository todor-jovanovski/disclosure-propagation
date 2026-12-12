# Smart Mobile Applications: the Disclosure Propagation app

Status: in progress on branch `app`; the first course component to be delivered.
This component is part of the thesis system ([spec 1.3](../spec.md#13-course-components)); this document describes it on its own, and the course presentation and demo are built from it.

## Problem

An individual investor holding US stocks cannot see how disclosures by other companies, such as a key customer's earnings or a supplier's bankruptcy, reach their holdings, nor how large their portfolio's plausible moves are in the coming days.

## What the app does

- Holdings entry (tickers and share counts) and a watchlist.
- Portfolio: Baseline ranges per holding and for the portfolio, and each holding's next relevant Event.
- This week: the Network event calendar, with Implied moves as context.
- Event detail: the Shock card with verbatim quotes, Reported figures next to consensus, the "spreads to" list with ranges and the filing evidence behind each Link, and a one-hop graph.
- Stock detail: customers, suppliers and competitors with evidence, Unnamed dependencies, headlines and the Track record.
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
4. In Settings, replay as of `2022-05-23 14:00`: the Portfolio shows the value at the close of 20 May with the portfolio's and each holding's Baseline ranges and their next Earnings Events, estimated.
5. Open This week: NVIDIA's release is expected on Wednesday 25 May, with the portfolio's 5-day range.
6. Open NVDA: its ranges, its recent Events and the companies whose returns move with it, labelled as a correlation rather than a company link.
7. Replay as of `2022-05-26 08:00`: the notification of NVIDIA's release arrives; tapping it opens the Event, and its disclosure opens the 8-K on EDGAR.
8. Once the network and the Shock cards are published: the Event's Shock card with its quotes, the companies it spreads to, and a Link followed to its quote in the filing.

## Status

- [x] TypeScript workspace (pnpm), API skeleton with the device token, and the client generated from its OpenAPI schema
- [x] Publishing the serving database (`uv run disprop api publish`), with its Run manifest
- [x] API endpoints for holdings, companies, Events, the portfolio, the calendar and updates, answering as of a moment, with leakage tests
- [ ] Links, Shock cards and Exposure in the API, once the model tables are published
- [x] App shell: tabs and stacks (Expo Router), the generated client, the connection with its device token in the secure store, the "as of" replay setting, and the offline cache (TanStack Query persisted to SQLite)
- [x] Screens: Portfolio, holdings entry, This week, Stock detail, Event detail and Settings
- [ ] Exposure and Track record screens, once Links and forecasts exist
- [x] Notifications: the updates feed, checked in the foreground and by a background task, passes each update through the delivery-policy seam in `src/ambient/` to a local notification, and a tap opens the Event
- [ ] Remote push through Expo's service, once the accounts it needs exist (an Expo account, a Firebase project, and the paid Apple Developer Program for iOS)
- [x] Demo script, replaying the real data of May 2022
- [x] Local iOS build run on the simulator against the real data
