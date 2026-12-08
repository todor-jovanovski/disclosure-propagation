# Impact ranges come from conformalized quantiles calibrated per group and adapted online

Predictive-track quantiles are calibrated with conformalized quantile regression (Romano, Patterson and Candès 2019), separately per Calibration group (market regime, Event class, size tercile, Target role) in the Mondrian style (Vovk, Gammerman and Shafer 2005), and adapted online with adaptive conformal inference (Gibbs and Candès 2021, 2024) so that coverage survives regime shifts rather than only holding on average.
The dynamically tuned form of Gibbs and Candès (2024) runs a grid of step sizes in parallel and weights them by their recent pinball loss, with the paper's grid and settings, so no step size is tuned on data: tuning one before the Pre-registration freeze would need outcomes joined to Events, and a fixed value from the literature fits our data only by chance.
It is preferred to decaying step sizes (Angelopoulos, Barber and Bates 2024), which settle on a stable distribution but react slowly to the regime shifts this thesis must survive.
Portfolio ranges use a joint bootstrap of whole-Event residual vectors across Targets, which preserves their correlation without a parametric model, and their coverage is shown empirically on random, sector-concentrated and index-like synthetic portfolios rather than claimed for arbitrary portfolios.
Baseline ranges, which cover holdings and the portfolio between Events, come from an exponentially weighted volatility model conformally calibrated on days without Events, so the app shows a calibrated range at all times and Events widen or shift it.

## Consequences

The product shows the Expected impact with 80% Impact ranges and 95% stress ranges, each with feature attributions, Link evidence and the Track record of its Calibration group.
Research reports coverage at 50, 80, 90 and 95% per group, interval width, the interval score (Gneiting and Raftery 2007) and pinball loss.
