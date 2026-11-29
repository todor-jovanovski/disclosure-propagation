# Lookahead is controlled in layers, not by prompting

Language-model outputs are protected from Lookahead by point-in-time inputs, Verified quotes for every Link and Shock statement, filings-only Links (except Inferred links after the Training cutoff, see [ADR-0010](0010-unnamed-counterparties.md)), and Masking of the Source before Shock typing, with the re-identification rate measured and used as a covariate.
Contamination is measured rather than assumed, by comparing effects before the Training cutoff with the Final holdout and by a lookahead-propensity covariate estimated from recall queries (Gao, Jiang and Yan 2025).
Channel and Quantity direction labels are replicated with chronologically consistent ChronoBERT encoders (He et al. 2026) whose training ends before each sample year, fine-tuned on labels that carry no outcome knowledge, and the core effects are re-estimated with them.

## Considered Options

- Prompt instructions to ignore outside knowledge: not relied on, given the documented limits of prompt-based fixes (Sarkar and Vafa 2024).
- ChronoGPT-Instruct as the main typing model: rejected; at 1.55 billion parameters with a 1,792-token context it cannot produce Shock cards from full releases.
