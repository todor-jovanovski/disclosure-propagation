# The company network has four Link types

Supply links (directed, with Dependency on both sides and Input specificity) and Competition links carry the core hypotheses.
Exposure links from firms to Market nodes carry shocks about shared inputs and end markets that firm-to-firm links miss; they recover the category-level disclosures that entity-only extraction drops (28.3% of relationship records in arXiv 2607.15640).
Ownership links between listed firms are a control for mechanical pass-through and a product feature, not an object of hypotheses.
Input specificity is an attribute because supplier shocks propagate mainly through specific inputs (Barrot and Sauvagnat 2016).
Market nodes use 6-digit Harmonized System codes for goods (about 5,600 products, e.g. memory chips separate from processors) and BEA detail commodity codes for services, with every HS code rolled up to its BEA parent through the Pierce and Schott (2012) concordance; BEA detail alone (about 400 commodities) would merge distinct product markets and blur the messenger mechanism, and free-text categories would be neither reproducible nor citable.

## Considered Options

- Partnership as its own type: rejected; real partnerships decompose into supply flows, and the remainder is marketing language that LLMs over-extract.
- Lender-borrower links: rejected; their shocks arise almost only in banking crises, leaving too few Events.
- Technology, geographic, board-interlock and complementary-product links: rejected; they are similarity or governance channels rather than channels for disclosure content, or are too rarely disclosed.
- Co-mention links: rejected; they are what the text-similarity and co-search baselines measure.

## Consequences

H3e is tested at both the HS and the BEA level.
Baseline networks are industry codes, BEA industry-level input-output links (Menzly and Ozbas 2010), product similarity replicated with the TNIC method (see [ADR-0003](0003-data-sources.md)), return correlation, EDGAR co-search and 13F co-ownership.
