---
status: superseded by ADR-0022
---

# Propagation hypotheses stop at two hops; deeper reach is measured, not assumed

Pre-registered hypotheses cover direct Links and explicit two-hop Path patterns (upstream chain, downstream chain, horizontal via a shared Customer, horizontal via a shared Supplier, and the messenger route through a Market node), with path weight equal to the product of Dependencies damped by the intermediate node's connectivity, and Ownership links never part of a path.
Deeper reach is a reported result: graph models are trained at depths of one to four hops against Rewired placebos, and the depth at which real Links stop beating the placebo is the finding.
Depth is not hard-coded because real-economy propagation beyond direct links is documented (Barrot and Sauvagnat 2016; Carvalho et al. 2021), and it is not left to a free graph neural network because production networks have short paths to hubs, so deep message passing converges on the market-wide movement that abnormal returns remove, and graph models on stock networks have underperformed linear baselines and lost to random graphs (Monte 2026).

## Consequences

Intraday data allows a speed test: two-hop Transfer is predicted to arrive later than one-hop Transfer if limited attention drives Propagation.
The product's exposure map shows reach only to the depth the research supports.
