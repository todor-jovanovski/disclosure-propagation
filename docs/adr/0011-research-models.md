# Research models are open-weights models with documented early cutoffs

Every language model whose outputs feed research results must have a documented training cutoff and fixed weights, and the Final holdout starts three months after the latest cutoff among them.
The main Research model is chosen by a pre-registered comparison on the gold set among documented-cutoff open models (gpt-oss-120b, cutoff June 2024, is the expected winner), with Claude Opus 5.5 as the quality reference; the open model is used unless it trails the reference by more than 5 F1 points on Link extraction or Channel classification, with gaps reported field by field and fine-tuning allowed only on human-verified labels.
The second-pass verifier comes from a different model family with a cutoff no later than August 2024, so the Final holdout starts in November 2024 instead of September 2026, about two years of lookahead-free Events instead of two months.

## Considered Options

- Claude as the main Research model: higher raw quality, but its June 2026 cutoff leaves a two-month clean holdout, its snapshots retire, and with temperature control removed its runs cannot be made deterministic.
- Qwen, DeepSeek and Mistral open models: rejected as the main Research model because their training cutoffs are not disclosed; only their release dates bound the cutoff, which would push the Final holdout start later than a documented early cutoff does.

## Consequences

Measurement noise from a weaker model attenuates effects rather than reversing them: misclassification shrinks effects by sensitivity plus specificity minus one (Aigner 1973), so the decision rule caps the loss at roughly 10-15%.
Claude is used for development and as the quality reference, never for outputs research results depend on, and it is excluded from the Labeling panel so that it is not graded against its own labels (see [ADR-0012](0012-gold-set.md)); fine-tuning never uses its labels.
All Research model outputs are produced with deterministic decoding and cached with model hash, prompt version and input hash.
The cutoff rule covers every model whose outputs feed features or results, including the passage-filter and content-comparison embedding models and the sentiment baseline; where a model's cutoff is undocumented, its release date is used as the bound.
The Labeling panel and the quality reference are exempt because their outputs only measure accuracy and never become features or fine-tuning labels.
Live Inferred links can only cover relationships the main Research model knew before its own cutoff (June 2024 for gpt-oss-120b); relationships formed later stay Unnamed dependencies until filings name them.
A live side-by-side comparison with a frontier model, which has no Lookahead on prospective Events, is an optional extension.
