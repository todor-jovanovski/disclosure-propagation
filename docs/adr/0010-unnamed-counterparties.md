# Unnamed counterparties are kept as Unnamed dependencies, not identified

When a filing discloses a counterparty without naming it ("Customer A, 17% of revenue"), the reliance is kept as an Unnamed dependency of the firm with its stated share, and no Link is created.
Dropping such disclosures was rejected because firms withhold customer identities for proprietary-cost reasons (Ellis, Fee and Thomas 2012), so their omission would bias the picture toward firms with little to hide; the share of a firm's revenue from Unnamed dependencies is a Target feature.

## Considered Options

- Identifying the counterparty from point-in-time evidence (the firm's earlier filings, the counterparty's own filings, XBRL concentration members or agreement exhibits, each with a Verified quote and a unique candidate): deferred by [ADR-0022](0022-lean-scope.md); it is the planned first step of identification and needs no language-model knowledge.
- Identifying it from the language model's background knowledge as an Inferred link, only for Events after the Training cutoff because before it that knowledge may come from later reporting: deferred with the evidence step, which must run first.
