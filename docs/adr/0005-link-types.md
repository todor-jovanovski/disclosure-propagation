# The company network has two Link types: Supply and Competition

Supply links (directed, with Dependency on both sides and Input specificity) and Competition links carry the core hypotheses, and both are extracted in one pass over annual reports.
Input specificity is an attribute because supplier shocks propagate mainly through specific inputs (Barrot and Sauvagnat 2016).

## Considered Options

- Exposure links from firms to Market nodes (6-digit Harmonized System codes for goods, BEA detail commodity codes for services): deferred by [ADR-0022](0022-lean-scope.md); they carry shocks about shared inputs and end markets that firm-to-firm links miss (28.3% of relationship records in arXiv 2607.15640), but need a hierarchical code classifier and the Pierce and Schott (2012) concordance.
- Ownership links between listed firms: deferred by ADR-0022; they are a control for mechanical pass-through and a product feature, not an object of hypotheses, and need 13F security mapping.
- Partnership as its own type: rejected; real partnerships decompose into supply flows, and the remainder is marketing language that LLMs over-extract.
- Lender-borrower links: rejected; their shocks arise almost only in banking crises, leaving too few Events.
- Technology, geographic, board-interlock and complementary-product links: rejected; they are similarity or governance channels rather than channels for disclosure content, or are too rarely disclosed.
- Co-mention links: rejected; they are what the text-similarity baseline measures.

## Consequences

Baseline networks are industry codes, product similarity replicated with the TNIC method (see [ADR-0003](0003-data-sources.md)) and return correlation; the input-output, co-search and co-ownership baselines are deferred.
Links live in one table of typed Links between typed nodes, so deferred Link types and node kinds are added as new values, not new structures.
