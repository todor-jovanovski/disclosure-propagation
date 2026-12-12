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
- Input: the thesis API, read-only; no research logic runs on the phone.

## Deliverables

- A presentation and document built from this file, and a live demo on a local build.
- Demo script: enter holdings, open This week, open a recent Event, follow a Link to its quote in the filing, receive a notification.

## Status

- [x] TypeScript workspace (pnpm), API skeleton with the device token, and the client generated from its OpenAPI schema
- [x] Publishing the serving database (`uv run disprop api publish`), with its Run manifest
- [x] API endpoints for holdings, companies, Events, the portfolio, the calendar and updates, answering as of a moment, with leakage tests
- [ ] Links, Shock cards and Exposure in the API, once the model tables are published
- [x] App shell: tabs and stacks (Expo Router), the generated client, the connection with its device token in the secure store, the "as of" replay setting, and the offline cache (TanStack Query persisted to SQLite)
- [x] Screens: Portfolio, holdings entry, This week, Stock detail, Event detail and Settings
- [ ] Exposure and Track record screens, once Links and forecasts exist
- [ ] Notifications
- [ ] Demo data and script
