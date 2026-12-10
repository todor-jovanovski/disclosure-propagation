# The Gold set is labeled by the author from a pre-fill by a model that is not a candidate

The author decides every Gold set label, starting from labels proposed by Qwen3, a model outside the candidate Research models, so that no candidate is graded against labels anchored on its own output; a random 20% of items is labeled blind, without the pre-fill, to measure anchoring.
The components are 50 annual reports with every relationship in the candidate sections, a 300-record precision audit of extracted Link records, 100 Events labeled per Channel, a 300-statement precision audit of extracted Shock statements, 200 6-K filings labeled as releases of new results or guidance or not, and 100 Item 5.02 filings labeled for CEO or CFO changes.
They are stratified by era, sector, size tercile and filer type, and split 30% development and 70% frozen test.
Test items come from firms outside the development sample, because sectioning, the passage filter and the prompts are developed on that sample's filings; tuning on a firm's reports makes its other reports easier through shared wording and counterparties.
Recall in annual reports is measured against the pooled relationships found by the Research model, the pre-fill model and the author's review.
Reported figures are checked automatically against XBRL facts filed later for the same period.

## Considered Options

- A Labeling panel of two frontier models from other families, with human adjudication of disagreements and a Consensus audit: deferred by [ADR-0022](0022-lean-scope.md); frontier APIs are paid and their free tiers allow about 20 requests a day.
- A second human annotator, or the same annotator relabeling blind after a delay: preferred by convention but unavailable.
- Pre-filling with a candidate Research model: rejected, because the author's corrections would anchor on that model's output and inflate its measured accuracy.

## Consequences

No human inter-annotator reliability can be reported; this is stated as a limitation.
Blind-versus-pre-filled agreement, test-retest stability of the Research model under prompt perturbation, and construct-validity checks on the Source's own reaction serve as ambiguity signals, and ambiguous fields are coarsened before the full corpus runs.
Construct-validity checks use only development-split Events, which are then excluded from H2b, so no outcome data from the analysis sample is seen before the Pre-registration freeze.
A labeling tool shows the pre-fill (or nothing, for blind items), the Verified quote and the annotation guide's rule for each field, so labeling applies written rules rather than domain expertise.
