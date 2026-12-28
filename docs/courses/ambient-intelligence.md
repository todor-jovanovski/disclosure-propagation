# Ambient Intelligence: context-aware delivery of portfolio updates

Status: in progress; the second course component, built on the device and waiting for live updates and an earnings season for its field study.
This component is part of the thesis system ([spec 1.3](../spec.md#13-course-components) and [16.2](../spec.md#162-context-aware-delivery)); this document describes it on its own, and the course presentation and demo are built from it.

## Problem

Updates about disclosures are useful only if they reach the user when they matter and when the user can act on them.
Notifying on every update causes alert fatigue, and notifying too rarely misses what matters.

## What it does

- Senses the user's context on the phone: motion activity, semantic places learned from the phone's own locations, calendar availability, charging, app use, and time of day with quiet hours.
- Takes each update's Urgency from the thesis API and estimates the user's Interruptibility from the context.
- Chooses a Delivery mode: notify now, add to the next Digest, or update only the home-screen widget, an ambient display of the portfolio's state.
- Starts from rules and adapts to the user's responses with a contextual bandit; raw context and learning stay on the device.
- Logs every decision with its context and probability, and the user's responses, for an offline comparison of policies.

## Design

### Urgency

Urgency is how much an update matters to the user now: the change it makes to the portfolio's Expected impact relative to its Impact range, weighted by exposure and by the time to the next trading session.
Expected impact comes only with the Predictive track (phase 10), so until then the API gives each update a Baseline Urgency, as the app shows Baseline ranges in place of Impact ranges ([ADR-0024](../adr/0024-delivery-on-the-device.md)):

- Exposure is the share of the portfolio's 1-day 80% Baseline range that the company can move: a holding's weight times its own range over the portfolio's.
- A watched company counts as if it were held at an equal weight, and a company linked to a holding counts through each such Link, by the Link's weight from the Dependency its filings state.
- Urgency is the exposure halved for every 12 hours until the next session opens, since the market cannot react before then.

The API computes it as of the moment like everything else it answers, so the leakage tests cover it, and each update carries its inputs.

### Sensing

| Sense | Source | What the policy reads |
|---|---|---|
| Motion | The motion coprocessor through `expo-location` | Still, walking, running, cycling, driving or unknown |
| Place | Location samples at a battery-light accuracy, kept four weeks on the phone | Home, work, another learned place, elsewhere or unknown |
| Calendar | `expo-calendar`, start and end times only | Busy now, minutes to the next event |
| Device | `expo-battery`, the app's state | Charging, low power, app open, minutes since last use |
| Time | The clock and the user's quiet hours | Hour, weekday, quiet |

Places are learned without labels: samples within 150 m for 10 minutes form a stay (Li et al. 2008), stays within 150 m form a place, home is where the most nights are spent and work where the most weekday office hours are; the user can confirm or change each label.
iOS does not tell an app whether the screen is on, so whether the app is open, and how long since it last was, stand in for screen state.
Motion, place and calendar are off until the user turns them on in Settings, and a sense that fails reads as unknown.

### Interruptibility

Rules from the literature on receptivity to notifications give a score from 0 to 1 (Pejovic and Musolesi 2014; Mehrotra et al. 2016; Pielot et al. 2017): 1 with the app open, a base by place (home 0.7, work 0.5, elsewhere 0.4), raised after recent use, lowered when walking or just before a calendar event, and capped while driving, exercising, busy in an event or in quiet hours.

### Policies

- **Always notify**: the baseline.
- **Rules**: notify when Urgency is at least 0.5, or at least 0.15 with Interruptibility at least 0.5; otherwise the Digest from Urgency 0.03, and below that only the widget.
- **Learned**: a contextual bandit with linear Thompson sampling (Agrawal and Goyal 2013) over ten features: Urgency, Interruptibility, holding or not, Earnings Event or not, moving, busy, quiet, app open and market open.
  It learns from every settled decision, whichever policy made it, so it starts from what the rule policy's decisions taught it, and it keeps its state apart for replays.

An update of Urgency 0.5 or more always notifies, under every policy.
The rules and the learned policy spread a share of their decisions, 10% by default, evenly over the three modes, and the app logs the probability of the mode it used: this keeps every mode possible in every context, which offline comparison needs.

### Which updates

Each check asks the API for the past day's updates and decides those that the log holds no decision on, oldest first.
It asks for a day rather than for what is newer than the last check, because a filing joins the feed minutes after its acceptance, or hours when only EDGAR's daily index lists it, and a check in between would pass it by for good.
Nothing filed before the app's first check is delivered, nor, in a replay, before the replay's moment.
A replay that begins again delivers its updates again: what an earlier one decided on filings after its moment is forgotten.
Without the permission to notify, an update goes to the widget and says why, and the evaluation leaves its decision out, since no policy had a choice.

### Rewards

A decision earns 1 when the user opens its update within two hours of its delivery, from the notification, the Digest, the widget or anywhere in the app, and -0.5 when the user dismisses the notification or answers it "Not now"; anything else earns 0.
The "Useful" and "Not now" buttons on each notification give the user's word directly.
Android does not tell the app when a notification is swiped away, so there only "Not now" earns -0.5.
A cost for every notification left unopened was rejected: it would teach the policy to avoid notifying when the user simply has not looked yet.

### Digest and widget

The Digest is one notification at the user's Digest times (08:00 and 18:00 by default), rescheduled whenever an update joins it, listing its updates most urgent first; it opens the Updates screen.
Each Digest time has its own notification, so an update waiting for a Digest at a time the user has since changed still comes at that time.
On Android, without the exact-alarm permission that Android 14 and later deny by default, the system may show the Digest up to three quarters of the wait late; the log keeps the scheduled time.
The widget shows the portfolio's value, its 1-day range in money, the next relevant Event, and the updates waiting, those delivered to the widget or the Digest and not yet opened; tapping it opens the Updates screen (calm technology, Weiser and Brown 1997).

### Saying why

The Updates screen gives each update's reason in one sentence, from what the policy read when it decided: "It waited for the Digest because your calendar had you busy", or "It came this way at random, as a few updates do so that delivery policies can be compared".
A system that acts on its own guesses about the user's situation should be intelligible: the user must be able to see what it took them to be doing, and correct it (Bellotti and Edwards 2001; Lim, Dey and Avrahami 2009 found that explanations of why raise understanding and trust).
Corrections are the switches of each sense, the quiet hours, the places and the policy itself, all under Settings, Delivery.

### Privacy

Raw readings, locations included, stay in the sensing modules on the phone, and the decision log keeps only what the policy read, such as "home" or "walking".
The log leaves the phone only when the user exports it from Settings, as JSON Lines.

## Ambient Intelligence concepts covered

- Ubiquitous sensing and context awareness: motion, place, calendar and device state.
- Reasoning under uncertainty about the user's state: Interruptibility from imperfect context, and Thompson sampling over the policy's uncertainty.
- Proactivity, and adaptivity through learning from feedback.
- Unobtrusiveness through calm technology: the widget and the Digest.
- Intelligibility: every delivery says why it came the way it did, from what was sensed.
- Privacy by design: raw context never leaves the device.

## Boundaries

- Code: `apps/mobile/src/ambient/` (sensing, context, policies, the bandit, the log, the Digest, the widget and the evaluation) and `apps/mobile/scripts/evaluate.ts`.
- Input: updates and their Urgency from the thesis API (`src/disprop/api/urgency.py`), and silent pushes from the live loop (`src/disprop/live/`) that wake the app to check for them.
- Output: delivery decisions and an exportable log for evaluation.

## Evaluation

- A single-user field study during an earnings season.
- Offline comparison of policies (always notify, rules, learned) on the logged decisions and responses: inverse propensity scoring, its self-normalized form (Swaminathan and Joachims 2015) and the doubly robust estimate (Dudík, Langford and Li 2011), with the learned policy and the reward model trained on the log's earlier half and every policy scored on its later half.
- Behavior measures: response rate, time to open, urgent updates delayed, interruptions per day, the time from a filing to the decision on its update, and what made the app check (a push, a background check, the user opening it).
- `pnpm --filter @disprop/mobile evaluate <log.jsonl>` prints both tables from an exported log.

## Deliverables

- A document (Word and PDF) and a presentation with speaker notes, built from this file by scripts beside them in the author's `data/courses/`, with marked places for the field study's results.
- A live demo, and the field-study results.

## Demo script

Steps 1 to 3 of the [Smart Mobile Applications demo](smart-mobile-applications.md#demo-script) come first: publish and serve, pair the phone, enter 10 AAPL, 5 MSFT and 20 NVDA, and watch AMD.

1. In Settings, Delivery, choose the Rules policy, and under Context turn on Motion, Places and Calendar; each asks for its permission.
2. Run the clock from `2022-05-25 22:15` (Central European Summer Time, as in that demo): the moment advances in real time, and at 22:22 NVIDIA's release arrives with a Baseline Urgency of about 0.23, 17 hours before the market opens.
   With the app open the user counts as receptive and it notifies; with the phone put away in quiet hours or a calendar event, it waits for the Digest.
3. Tap "Not now" on a notification, or open one: the Updates screen, behind the bell, lists each update with its Delivery mode, its Urgency and why it came that way, and Settings, Delivery counts the decisions settled.
4. Add the Portfolio widget to the home screen: it shows the portfolio's value, its range for the day and the updates waiting.
5. Export the decision log from Settings, Delivery and run `pnpm --filter @disprop/mobile evaluate` on it.

## Status

- [x] Urgency from API outputs: a Baseline Urgency on each update, and releases at companies linked to a holding as updates
- [x] Context sensing and the context model: motion, places learned on the device, calendar, charging, app use, time and quiet hours
- [x] Rule policy, Interruptibility rules, the Digest and the widget (iOS and Android)
- [x] Decision and response log with propensities, rewards, and its export
- [x] Each update's reason in the app, from the context the policy read
- [x] Learned policy: linear Thompson sampling with exploration and the urgent guardrail
- [x] Offline evaluation: IPS, SNIPS, doubly robust and the behavior measures, as a script on the exported log
- [x] A running replay, for the demo and for testing the policy against the real timing of a past season
- [x] Run on an Android phone: motion, places and calendar, the background check in a headless start, notifications and their buttons, the Digest, the widget and the log's export
- [ ] Run on an iPhone: the same, and whether a background launch reads as one; it needs a signing team of the author's own in Xcode
- [x] Live updates for the field study, built ([ADR-0025](../adr/0025-live-filings-and-silent-push.md)): the live pipeline polls EDGAR and wakes the app with a silent push, and each decision logs what made the app check and how long after the filing it decided
- [ ] Live updates running: the live loop deployed on the GPU machine, and the accounts remote push needs (the paid Apple Developer Program, an Expo project)
- [x] Document and presentation, but for the field study's results
- [ ] Pilot: a running replay of a past season on the phone before the field study
- [ ] Field study and offline evaluation
