# Research models are open-weights models with documented early cutoffs that run on one low-end GPU

Every language model whose outputs feed research results must have fixed weights and a training cutoff, documented or bounded by its release date, no later than August 2024, and the Final holdout starts in November 2024, three months after the latest allowed cutoff.
The main Research model is chosen by a pre-registered comparison on the Gold set development split among such models that run on the available GPU: gpt-oss-20b (cutoff June 2024) is expected, gpt-oss-120b (same cutoff) joins if an 80 GB GPU is available, and Gemma 3 (cutoff August 2024) is the candidate from another family.
No second-pass verifier runs: quotes are verified by string matching, and accuracy is measured against the author's labels (see [ADR-0012](0012-gold-set.md)).

## Considered Options

- Claude or another frontier model as the main Research model: higher raw quality, but its recent cutoff leaves a holdout of weeks, its snapshots retire, so nobody could run it again, and corpus-scale use is paid.
- Free hosted tiers for corpus runs: far too small, at about 20 requests a day on Gemini's free tier and 200,000 tokens a day for gpt-oss-120b on Groq's (checked on 5 December 2026).
- Qwen, DeepSeek and Mistral open models: not Research models because their training cutoffs are not disclosed, which would push the Final holdout start later; for that reason Qwen3 can serve as the Gold set pre-fill model.
- A verifier from a second family and a frontier quality reference: deferred by [ADR-0022](0022-lean-scope.md); the first doubles the compute, the second needs a paid API.

## Consequences

Measurement noise from a smaller model attenuates effects rather than reversing them (Aigner 1973); without a frontier reference the gap to the frontier is not measured, only accuracy against human labels.
All Research model outputs are produced with greedy decoding and cached with model hash, runtime, prompt version and input hash; the cache, not a rerun, is what repeats them exactly ([ADR-0017](0017-pipeline-and-reproducibility.md)).
The cutoff rule covers every model whose outputs feed features or results, including the FinBERT sentiment baseline; the Gold set pre-fill model is exempt because its outputs are only proposals the author decides on.
Fine-tuning, if needed, uses only human-decided Gold set development labels.
