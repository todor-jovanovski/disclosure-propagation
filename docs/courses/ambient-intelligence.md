# Ambient Intelligence: context-aware delivery of portfolio updates

Status: planned; the second course component.
This component is part of the thesis system ([spec 1.3](../spec.md#13-course-components) and [16.2](../spec.md#162-context-aware-delivery)); this document describes it on its own, and the course presentation and demo are built from it.

## Problem

Updates about disclosures are useful only if they reach the user when they matter and when the user can act on them.
Notifying on every update causes alert fatigue, and notifying too rarely misses what matters.

## What it does

- Senses the user's context on the phone: motion activity, semantic place from visited locations, calendar availability, screen and charging state, and time of day.
- Scores each update's Urgency from the thesis outputs and estimates the user's Interruptibility from context.
- Chooses a Delivery mode: notify now, add to the next Digest, or update only the home-screen widget, an ambient display of the portfolio's state.
- Starts from rules and adapts to the user's responses with a contextual bandit; raw context and learning stay on the device.

## Ambient Intelligence concepts covered

- Ubiquitous sensing and context awareness.
- Reasoning under uncertainty about the user's state.
- Proactivity, and adaptivity through learning from feedback.
- Unobtrusiveness through calm technology (Weiser and Brown 1996): the widget and the Digest.
- Privacy by design: raw context never leaves the device.

## Boundaries

- Code: `apps/mobile/src/ambient/` (sensing, context model, delivery policy and logs) and the widget.
- Input: updates and their Urgency inputs from the thesis API.
- Output: delivery decisions and an exportable log for evaluation.

## Evaluation

- A single-user field study during an earnings season.
- Offline comparison of policies (always notify, rules, learned) on the logged decisions and responses: response rate, time to open, urgent updates delayed, and interruptions per day.

## Deliverables

- A presentation and document built from this file, a live demo, and the field-study results.

## Status

- [ ] Context sensing and the context model
- [ ] Urgency from API outputs
- [ ] Rule policy, Digest and widget
- [ ] Learned policy
- [ ] Field study and offline evaluation
