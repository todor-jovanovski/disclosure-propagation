# Hypotheses and forecasts come from two separate modeling tracks

The Explanatory track tests the Sign matrix with panel regressions of Transfer and Drift on Shock content interacted with Target role, Dependency and Input specificity, controlling for the Source's own reaction, industry-by-date fixed effects and baseline connections, with standard errors clustered by date and Target, false-discovery-rate control and t > 3 for headline claims.
The Predictive track forecasts quantiles at each Prediction moment with gradient-boosted quantile regression as the main model and a linear quantile twin restricted to the theory's interactions; baseline networks and content representations (none, FinBERT sentiment, the taxonomy) are swappable inputs to the same model, and the product uses the model with the lowest walk-forward pinball loss.
[ADR-0027](0027-autoencoder-comparison.md) adds Feature representations, the features themselves or an autoencoder's compression of them, and keeps the product to models that read the features themselves.
Separate tracks exist because prediction-optimized models cannot test pre-registered hypotheses and hypothesis-testing regressions underuse the data for forecasting; disagreement between the tracks about whether content matters is itself reported.

## Considered Options

- A relational graph network for a one-to-four-hop depth ablation: deferred with multi-hop Propagation by [ADR-0022](0022-lean-scope.md).
- Raw text embeddings as a content representation: deferred by ADR-0022; they need an embedding model with an early cutoff and add an ablation without testing a hypothesis.
- Ownership pass-through as a control: deferred with Ownership links.

## Consequences

Both tracks read the same features, so neither can quietly use information the other lacks.
Predictive-track forecasts carry per-prediction feature attributions (TreeSHAP for the tree models) so that the product can show why a range is shifted, keeping interpretability without restricting the forecasting model.
The Predictive track is the Applied Machine Learning course component (spec section 1.3).
