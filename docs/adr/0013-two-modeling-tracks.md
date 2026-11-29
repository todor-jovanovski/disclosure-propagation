# Hypotheses and forecasts come from two separate modeling tracks

The Explanatory track tests the Sign matrix with panel regressions of Transfer and Drift on Shock content interacted with Target role, Dependency and Input specificity, controlling for the Source's own reaction, industry-by-date fixed effects, baseline connections and Ownership pass-through, with standard errors clustered by date and Target, false-discovery-rate control and t > 3 for headline claims.
The Predictive track forecasts quantiles at each Prediction moment with gradient-boosted quantile regression as the main model, a linear quantile twin restricted to the theory's interactions, and a relational graph network used only for the depth ablation; baseline networks and content representations (none, sentiment only, the taxonomy, raw embeddings) are swappable inputs to the same model, and the product uses the model with the lowest walk-forward pinball loss.
Separate tracks exist because prediction-optimized models cannot test pre-registered hypotheses and hypothesis-testing regressions underuse the data for forecasting; disagreement between the tracks about whether content matters is itself reported.

## Consequences

Both tracks read the same features, so neither can quietly use information the other lacks.
Predictive-track forecasts carry per-prediction feature attributions (TreeSHAP for the tree models) so that the product can show why a range is shifted, keeping interpretability without restricting the forecasting model.
