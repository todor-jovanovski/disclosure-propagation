# Unnamed counterparties are identified by evidence first, by the language model only after the Training cutoff

When a filing discloses a counterparty without naming it ("Customer A, 17% of revenue"), its identity is established first from point-in-time evidence: the firm's earlier filings, the counterparty's own filings, XBRL concentration members or agreement exhibits, each with a Verified quote and a unique candidate.
Only for Events after the Training cutoff may the language model's background knowledge identify it, producing an Inferred link with a confidence score, because before the cutoff that knowledge may come from later reporting; whatever remains unidentified is kept as an Unnamed dependency on the firm.
Dropping unnamed counterparties was rejected because firms withhold customer identities for proprietary-cost reasons (Ellis, Fee and Thomas 2012), so their omission would bias the network toward firms with little to hide.

## Consequences

The Final holdout compares predictions with and without Inferred links, a lookahead-free test of whether language-model identification of hidden relationships adds value.
Later disclosures that name a counterparty grade earlier inferences but are never used as inputs to them.
The product uses the same network as the research, including Inferred links for live Events.
