# Lookahead is controlled in layers, not by prompting

Language-model outputs are protected from Lookahead by point-in-time inputs, Verified quotes for every Link and Shock statement, filings-only Links, and Masking of the Source before Shock typing, with the re-identification rate measured on a sample and used as a covariate.
Contamination is measured rather than assumed, by comparing effects before the Training cutoff with the Final holdout.
Masking draws the Source's names and tickers from its dated aliases and its brand and product-line names from its own annual reports, listed by the Research model with verified quotes, so unmarked brands such as "Model Y" or "737 MAX" are masked too.

## Considered Options

- Prompt instructions to ignore outside knowledge: not relied on, given the documented limits of prompt-based fixes (Sarkar and Vafa 2024).
- Replicating Channel and Quantity direction labels with chronologically consistent ChronoBERT encoders (He et al. 2026), and a lookahead-propensity covariate from recall queries (Gao, Jiang and Yan 2025): deferred by [ADR-0022](0022-lean-scope.md); the first needs an encoder fine-tuned for each sample year, the second a further pass of recall queries.
- Brand names from the terms a Source marks with a trademark sign in its filings: rejected on 10 December 2026, because 13 of the 48 development-sample firms mark nothing in their 2022 releases and annual report (Tesla, Ford, GM, Boeing, Hasbro, Spirit among them) and about one marked term in five or six is another firm's (Microsoft in AMD's filings) or a standard or index (Bluetooth, S&P 500).
- Masking names and tickers only: rejected, because the sample's auto and aerospace Sources would stay recognizable from their product names.
- ChronoGPT-Instruct as the main typing model: rejected; at 1.55 billion parameters with a 1,792-token context it cannot produce Shock cards from full releases.
