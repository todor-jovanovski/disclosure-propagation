# The Gold set is labeled by the author from a pre-fill by a model that is not a candidate

The author decides every Gold set label, starting from labels proposed by Qwen3, a model outside the candidate Research models, so that no candidate is graded against labels anchored on its own output; a random 20% of items is labeled blind, without the pre-fill, to measure anchoring.
The components are 50 annual reports, with every passage the filter selects labeled for every relationship it states and 1,000 of the passages it rejects labeled the same way, a 300-record precision audit of extracted Link records, 100 Event disclosures labeled per Channel, a 300-statement precision audit of extracted Shock statements, 200 6-K filings labeled as releases of new results or guidance or not, and 100 Item 5.02 filings labeled for CEO or CFO changes.
They are stratified by era, sector, size tercile and filer type, and split 30% development and 70% frozen test by firm.
Every item comes from firms outside the development sample, because sectioning, the passage filter and the prompts are developed on that sample's filings; tuning on a firm's reports makes its other reports easier through shared wording and counterparties.
Recall in annual reports is measured against the pooled relationships found by the Research model, the pre-fill model and the author's review.
Reported figures are checked automatically against XBRL facts filed later for the same period.

## Design

- **Frames.** Each component is drawn from the filings the full corpus covers, filed while their filer was in the Universe: annual reports and the 6-K and 5.02 filings from 2015, Shock card disclosures from 2017, when Events start.
- **Strata.** Era (2015-2019, 2020-2022, 2023 to the Final holdout, and the holdout from November 2024) gets equal allocation, so accuracy before and after the Training cutoff is compared on equal footing, which bears on Lookahead; filer type (domestic or foreign forms) is allocated in proportion with at least one unit per era; the Fama-French 12 sector of the SIC code at filing and the size tercile among the Universe at filing are spread by systematic sampling over each stratum sorted by them.
  Every unit and item keeps its chance of being drawn, so estimates are weighted back to the corpus.
- **Split.** A random 30% of firms are development and the rest test, and each split's items are drawn from its own firms, so no firm appears in both and the 30/70 sizes are exact.
- **Annual reports.** The 50 reports' selected passages are labeled exhaustively; the rejected sample is stratified by the filter signal a passage lacks: 20% from passages that name an organization but use no relationship word, 60% from those with a relationship word but no organization name the filter knows, and 20% from those with neither, since missed relationships are likeliest in the first two.
  A passage is the labeled item, and its key is a hash of its text, so labels survive a rebuilt store.
- **Screens.** The 6-K and 5.02 filings are drawn in two phases: a pool four times the size (800 and 400) whose documents are read, then 75% of the labeled filings from those passing the keyword screen and 25% from those failing it, so the screens' recall is measured, not assumed.
- **Shock cards.** Each item is one disclosure that is an Event on its own, labeled per Channel with Quantity direction, Scope, timing and Novelty, and with its Release kind, matching how statements are extracted per disclosure; 60% are 8-K Earnings Events, 20% 6-K releases and 20% Material Events.
  6-Ks and 5.02 filings are Events only once classified, so each stratum is an ordered random reserve of disclosures, those failing their screen left out, labeled in order until the stratum has its quota of Events; the author marks a disclosure that is not an Event, which also skips it.
- **Audits.** The Link and statement audits show the evidence (the passage and the counterparty's name, or the statement's quote in its disclosure) but not the Research model's fields, which the author labels from the Qwen3 pre-fill or blind, so audit labels are not anchored on the candidate either.
- **Recall pooling.** After a candidate runs, its Link records that match no label are shown to the author, who adds the relationships that were missed; recall and precision are measured after that review.

## Considered Options

- A Labeling panel of two frontier models from other families, with human adjudication of disagreements and a Consensus audit: deferred by [ADR-0022](0022-lean-scope.md); frontier APIs are paid and their free tiers allow about 20 requests a day.
- A second human annotator, or the same annotator relabeling blind after a delay: preferred by convention but unavailable.
- Pre-filling with a candidate Research model: rejected, because the author's corrections would anchor on that model's output and inflate its measured accuracy.
- Labeling every passage of the reports' kept sections: the 50 drawn reports hold 38,417 passages and 20.2 million characters there, against 7,629 selected passages and 1,000 rejected ones with 7.0 million characters, about a third of the reading (roughly 215 hours against 75 at 260 words a minute), while the filter's recall is still measured.
- Labeling only the 6-Ks and 5.02 filings that pass their keyword screens: rejected, because the screens' recall would be unknown.
- Splitting items rather than firms: rejected, because a firm's filings share wording and counterparties, which would carry development-split tuning into the test split.

## Consequences

No human inter-annotator reliability can be reported; this is stated as a limitation.
Blind-versus-pre-filled agreement and test-retest stability of the Research model under a reworded prompt, beyond what a second reading in the same words changes, serve as ambiguity signals, and ambiguous fields are coarsened before the full corpus runs.
Construct-validity checks against the Source's own reaction, planned here at first, were dropped by [ADR-0028](0028-explanatory-specification-and-live-forecasts.md), so no outcome at all is seen before the Pre-registration freeze; Events of the development split stay excluded from H2b, because their labels shape the prompts.
A labeling tool shows the pre-fill (or nothing, for blind items), the Verified quote and the annotation guide's rule for each field, so labeling applies written rules rather than domain expertise.
Filter recall rests on 1,000 sampled passages rather than every rejected one, so it carries a sampling interval; and a filter changed after labeling selects passages nobody labeled, which are labeled before the filter's recall and the extraction's accuracy are measured again.
Novelty is labeled from the Source's earlier disclosures, which the tool fetches on demand; the gold corpus holds no Source history, so Novelty is evaluated on the full corpus's outputs.
The sample and the labels are kept in git ([ADR-0023](0023-gold-set-in-git.md)).
