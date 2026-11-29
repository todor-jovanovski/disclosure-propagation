# The Gold set is built by a model panel with human adjudication, without a second human annotator

The Gold set has four components: 200 fully annotated annual reports, a 1,000-record precision audit of extracted Link records, 300 fully annotated Shock cards and 500 materiality labels, stratified by era, sector, size and filer type, split 30% development and 70% frozen test.
Labels come from a Labeling panel of two models from different families, excluding the quality reference, under rule-based definitions in a written annotation guide; a human adjudicates every panel disagreement and checks a random Consensus audit of about 200 agreed items, so every reported accuracy rests on labels with a known error rate.
Human inter-annotator reliability is not measured because no second annotator is available; panel disagreement rates, test-retest stability of the Research model under prompt perturbation, and construct-validity checks on the Source's own reaction replace it as ambiguity signals, and fields that remain ambiguous are coarsened before the full corpus is processed.
Construct-validity checks during this design phase use only development-split Events, which are then excluded from hypothesis H2b, so no outcome data from the analysis sample is seen before the Pre-registration freeze.

## Considered Options

- A second human annotator, or the same annotator relabeling blind after a delay: preferred by convention but unavailable.
- Panel consensus without any human review: rejected because shared model errors would be invisible and RQ1, the measurement contribution, would rest on agreement between models alone.

## Consequences

No human accuracy ceiling can be reported; this is stated as a limitation.
Where a panel member shares a family with a candidate Research model, the model comparison is also reported on human-adjudicated and audited items only.
Adjudication presents both panel labels, their rationales, the Verified quote and the guide's rule for the field, so it is the application of written rules rather than domain expertise.
