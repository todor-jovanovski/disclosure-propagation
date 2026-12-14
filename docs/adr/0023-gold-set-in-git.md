# The Gold set's sample and labels are kept in git

Data never goes into git, with one exception: the drawn Gold set sample and the author's labels live under `gold/` in the repository.
They are the author's own work rather than data recomputable from its sources, they must stay fixed while the store is rebuilt around them, they are small, and they are an appendix of the thesis whose every change should be reviewable.
`gold/sample` holds the drawn units and items with the draw's Run manifest, and `gold/labels` one JSON Lines file per component, to which each saved label is appended: a correction is a later line for the same item, and the latest line counts, as corrections are appended elsewhere in the store ([ADR-0016](0016-data-storage.md)).

## Considered Options

- Under `data/`, with a backup of its own: labels would share the store's lifecycle and backups but lose versioning and review, and a rebuilt store must never take the labels with it.
- A labeling application's database, such as Label Studio's: the labels would live outside the repository in a format the evaluation code does not own.

## Consequences

The repository is public, so the Gold set is published with it, which lets others check every label and measure their own models against it.
The files hold SEC accession numbers and CIKs, strata from SEC data (era, filer type, SIC code and sector), the author's decisions, and quotes from SEC filings, which are in the public domain.
Nothing derived from licensed prices is kept: the size tercile a unit was drawn by comes from Alpaca's prices, so it is recomputed from the store when an estimate needs it, and the personal-use licenses are untouched.
Pre-fills and model outputs stay in `data/`, since the language-model cache reproduces them.
A drawn sample is never redrawn, because labels refer to its items; the draw refuses to write over it.
