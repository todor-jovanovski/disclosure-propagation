---
status: accepted
---

# The hypotheses run as one specification, ablations share the main model's rows, and live forecasts are logged by a loop of their own

On 27 December 2026 the parts of the design that wait for no result were completed, which settled what the earlier documents left open.
Everything here was written and tested on synthetic data before any outcome was joined to an Event, and stays open to change until the `preregistration` tag.

## The Explanatory track

- **One row per Event and firm.**
  A firm linked to the Source as both Customer and Competitor moved once, so it is one row with both roles, instead of two rows with the same outcome.
- **Every shock enters alone and by role.**
  The terms alone reach the control firms too, so a role's terms measure what the Link adds to what the disclosure does to the Target's whole industry; without them, a shock that moves a whole industry would look like Propagation.
- **A term is a row of the Sign matrix**, with realized and forward-looking statements summed, since the matrix makes no prediction by timing; each timing alone is a robustness run.
  The shocks without a prediction enter beside the rows.
- **A term stated by fewer than 30 Events is not estimated**, and is reported as such.
- **H3d and H3e read one number per role**, the sum of the shocks with the sign the matrix predicts, so that Dependency is tested once per side instead of in every cell.
- **The main run ends before the Final holdout**; HL alone reads the holdout's Events, once it is opened.

- **No outcome is read before the freeze, without exception.**
  The construct-validity checks that ADR-0012 allowed on development-split Events are dropped: some thirty disclosures could not show whether a field is valid, and joining their returns would have needed a way around the tag.
- **How often the Research model sees through Masking is measured** on a fixed tenth of the Event disclosures: it names the company behind the masked text, and the Explanatory track tests whether effects differ where it was right.

## The Predictive track

- **An ablation changes what the main model reads, never which rows it forecasts**, so its loss pairs up with the main model's row by row.
  Without the statements the model keeps the surprise measures and the guidance changes, since the question is what the statements add to the numbers.
  With a baseline network it loses everything that only the extracted Links know, the role among it.
- **The linear twin** reads the firms' state and the theory's interactions, is fitted with a smoothed pinball loss (He et al. 2023) and tunes a ridge penalty over twelve values, the same budget as every other model.
- **The average Transfer to the Target's industry** is a baseline for Transfer, and **the Source reaction times the return correlation** for Drift alone, because before the reaction there is nothing to multiply.
- **A portfolio's range resamples whole past days of errors**, each holding a different firm's.
  Drawing with replacement within a day, as first written, gave two holdings the same error and made 80% ranges cover 90 to 93% of the time in a synthetic check.

## Live forecasts

- `disprop forecast train` fits the evaluated forecaster on everything resolved by a day, as a version that is never changed; it needs the Final holdout opened, because it trains past its start.
- A second loop, `disprop live forecast`, types new disclosures and forecasts them, because that takes minutes and polling EDGAR must not wait.
  It reads a corpus of its own, `live`: the Universe's disclosures of the last 800 days, live filings included.
- A Pre-event forecast is made for every release that a calendar feed dates to the day, once the night's prices are in, and named `expected-<cik>-<date>` until the release gives it its Event.
  Dates estimated from a company's past releases serve the app's calendar only, because they miss by days too often to forecast the reaction of one.
- Each forecast is a line in the file of its day, and a closed day's hash covers the file and the hash before it, so a change to any day shows in every later one.
  The loop commits the hashes and never pushes: the push that dates them for others is the author's.

## Considered Options

- The Sign matrix by timing as well: twice the cells, without a prediction that tells them apart.
- Regressions on linked pairs alone: they cannot tell Propagation from an industry's common move.
- A forecaster that adds a baseline network to the extracted one: the main model already reads all three.
- Rewired placebos on a sample of the Events: the full run takes about thirteen hours on a laptop and resumes, so little is gained.
- Forecasting inside the live loop: a busy evening would delay the polls, and with them the measured latency.
- Hashing each forecast into git: thousands of commits a season for the same evidence.
- Forecasting a release five sessions ahead, for the app's week: it would read less than the Pre-event forecasts whose coverage is evaluated, made the evening before.

## Consequences

- The [Pre-registration](../preregistration.md) states each of these as the tests will run them.
- The app shows Impact ranges, their attributions, Hidden exposure and the Track record from the same tables, and Baseline ones while there is no forecast, without a change to the app.
- Live forecasts need the GPU machine to stay up; filings accepted while it is down are read when it returns, and get no Release forecast if their Day 0 has closed.
