# Context-aware delivery runs on the device, from a Baseline Urgency, with every decision's probability logged

The Ambient Intelligence component decides on the phone how each update reaches the user.
The API gives each update its Urgency and the inputs behind it; the phone senses the user's context, estimates Interruptibility by rules, and a delivery policy chooses the Delivery mode.
Until the Predictive track is frozen, Urgency is a Baseline Urgency, as each range is a Baseline range: the share of the portfolio's 1-day Baseline range that the update's company can move, halved for every 12 hours until the next session opens.
A holding counts by its weight, a watched company as if it were held at an equal weight, and a company linked to a holding through each such Link, by the Link's weight from the Dependency its filings state.

The senses are motion activity, semantic places learned on the device from its own location samples and labeled home or work by when the user is there, calendar availability, charging, whether the app is open and when it last was, the time of day and quiet hours.
iOS does not tell an app whether the screen is on, so app use stands in for screen state.
Raw readings never leave the phone: the decision log keeps only what the policy read, such as "home" or "walking".

Three policies share one interface: always notify, rules, and a learned one, a contextual bandit with linear Thompson sampling that learns from every settled decision, whichever policy made it.
The rules and the learned policy spread a share of their decisions over every mode, and each decision logs the probability of the mode it used, so that the policies can be compared offline on the same log by inverse propensity scoring and doubly robust estimates.
An update of Urgency 0.5 or more always notifies, under every policy and without exploration.
A decision's reward is 1 when the user opens the update within two hours of its delivery, wherever it reached them, and -0.5 for a notification dismissed or put off with its "Not now" button.

The home-screen widget, the ambient display, uses expo-widgets on iOS and Android.

## Considered Options

- Urgency computed on the phone from raw inputs: the computation would be duplicated outside the as-of tests that check everything the API answers.
- Places set by hand only: lighter, but it would skip the learning of semantic places that the course covers; the user can still confirm or change each learned label.
- Geofences around learned places: iOS monitors at most 20 regions, and background location updates at a low accuracy, only after moving 100 m, already wake the app on a change of place.
- A deterministic policy with no exploration: offline comparison would then need assumptions about what the user would have done with a mode never used in a context.
- A reward with a cost for every notification not opened: it would teach the policy to avoid notifying when the user simply has not looked yet; only a dismissal or "Not now" says the interruption was unwelcome.

## Consequences

The learned policy keeps its state apart for replays, so that a replay never trains the live one.
An update is delivered within a day of its filing or not at all: each check asks for the past day and skips what the log has decided, as the live pipeline's push does, since a feed read by acceptance time from the last check on would lose every filing that the pipeline reads after the check.
A replay that begins again forgets what an earlier one decided on filings after its moment, so that a demo and the pilot can be repeated.
Without the permission to notify, an update goes to the widget alone, and its decision is marked and left out of the evaluation.
Android does not tell the app when a notification is swiped away, so there only "Not now" earns -0.5; and without the exact-alarm permission, which Android 14 and later deny by default, Android may show the Digest up to three quarters of the wait late, while the log keeps its scheduled time.
The field study runs on an iPhone, where neither applies.
Without remote push, the app decides only when the user opens it or when iOS runs its background check, whose timing follows how the user has used the app, so decision moments would follow the very context the policy learns about; waking the app as a filing arrives needs remote push, and so the paid Apple Developer Program, which the author chose on 16 December 2026; the live pipeline's silent pushes are decided in [ADR-0025](0025-live-filings-and-silent-push.md), and each decision logs what made the app check.
The field study runs on live updates from the live pipeline (spec 15), chosen on 16 December 2026 over a running replay of a past earnings season, whose news the user could already know the outcome of; a running replay serves as its pilot on the phone.
Once the Predictive track is frozen, Urgency switches to Expected impact without a change to the app, as the ranges switch to Impact ranges.
