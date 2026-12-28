# Hypotheses are frozen by a git tag before outcomes are joined to Events

All hypotheses, the Sign matrix, metrics, filters, model sets and decision rules are recorded in [docs/preregistration.md](../preregistration.md) and frozen by a tagged commit before any outcome data is joined to Events, so the tag's timestamp is the evidence of pre-registration.
Every pre-registered hypothesis is reported whatever its result, and anything added after the freeze is labeled post hoc.
Forecast comparisons use Diebold-Mariano tests and the Model Confidence Set (Hansen, Lunde and Nason 2011); Impact range coverage uses tests after Kupiec (1995) and Christoffersen (1998), all of them by session rather than by forecast ([ADR-0027](0027-autoencoder-comparison.md)).
The Final holdout opens by a tag of its own, `final-holdout`, set on the commit whose frozen models are evaluated on it: until it exists, code that would score the holdout refuses, as code that joins outcomes does before `preregistration`.

## Considered Options

- An embargoed registration on the Open Science Framework, which adds a third-party timestamp: deferred, because it publishes under the author's name; it can still be added any time before the Final holdout is opened.
