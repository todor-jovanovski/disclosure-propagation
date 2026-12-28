---
status: accepted
---

# An autoencoder's latent values are compared with the features themselves as LightGBM's input

In December 2026 the professor of Applied Machine Learning approved the course project and asked for a second approach beside it: a pretrained autoencoder used solely for dimensionality reduction, whose latent vector LightGBM then trains on as it does on the features, and a comparison of the two.
The Predictive track therefore gets a second dimension beside its content representations ([ADR-0013](0013-two-modeling-tracks.md)): the Feature representation, the form in which the main model reads a forecast's features.

Three versions share everything but what LightGBM reads: the features themselves, the latent values of an autoencoder, and as many principal components.
Principal components are the yardstick the professor did not ask for: they tell a loss or gain that comes from compressing at all from one that comes from the autoencoder's curves.
A fourth forecaster, the firm's own volatility without any learning, shows how much there is to compare.

- **Pretrained means pretrained on our own feature rows, without outcomes.**
  For each test period the autoencoder is trained on exactly the rows its LightGBM is fitted on, from before the calibration year, then frozen, and only its encoder is used.
  A representation's interface takes no outcome, so none can reach it.
- **The whole feature row is compressed**, every group of [spec 11.2](../spec.md#112-features) that the Prediction moment knows, after each column is scaled by the normal scores of its ranks.
- **Every version forecasts in units of the firm's Typical move** before the Event, its mean absolute abnormal return with recent days weighing more, and is scored in returns.
  Outcomes spread in proportion to a firm's volatility, which trees approximate in steps: on 1.1 million stand-in rows with made-up outcomes LightGBM on raw returns lost to one distribution scaled by volatility (74.30 against 74.22 basis points), and in units of volatility, where it starts from that distribution, it beat it (74.16) in a third of the time.
  The unit was first the 60-session standard deviation of abnormal returns; on 1.08 million real company-days without Events the Typical move lost less in every test year from 2020 to 2024, 1.2% over all five, since a standard deviation squares each return and one jump keeps it high for 60 sessions.
  What an autoencoder is compared on is thus what it keeps beyond the volatility every version is given.
- **Every version gets the same budget**: twelve tuning trials over the same twelve LightGBM settings; a compressed version's trials also draw 8, 16, 32 or 64 values, three trials each.
- **The comparison is pre-registered and two-sided**, with no predicted winner, and decided on one number: the pinball loss of Transfer at the Release moment, by a Diebold-Mariano test on session means.
  The other five outcomes and moments are reported beside it, and so are four other seeds of the autoencoder, since no test of its forecasts sees the luck of its training.
- **The app keeps the version on the features** even if a compressed one forecasts better, because the attributions every forecast carries would then name "latent value 7" instead of a firm's size or a Shock statement.

## What to expect

The published evidence points both ways, so no direction is predicted.
Du et al. (2023) feed an autoencoder's code of card transactions to LightGBM, this design, and report a Matthews correlation 4% above plain LightGBM's, on a dataset whose columns were principal components already.
Alsheref (2026), read in its abstract only, finds an autoencoder's features clearly worse for loan defaults, a ROC-AUC of 0.62 against 0.76.
Grinsztajn, Oyallon and Varoquaux (2022) give a reason to expect a loss: trees gain from columns that each mean something and lose when the columns are rotated into mixtures, which is what a compression does.

## Considered Options

- A ready-made pretrained encoder: the ones published for tables predict rather than compress, and none knows these columns.
- A pretrained text model over the filings' text: a different question, the raw text embeddings of [future work](../future-work.md); the professor asked to compress the data LightGBM already reads.
- One autoencoder trained once on all years: its latent values would carry later years' features into earlier tests.
- Training the encoder together with the forecast: it would no longer be used solely for dimensionality reduction, and could overfit the outcome.
- A fixed number of latent values: on 1.4 million stand-in rows the variance kept rises with every size tried, and the right size depends on content columns no one has seen yet, so the tuning year chooses it, within the same budget.
- An autoencoder without regularization: an Event's features repeat for each of its Targets, so the first fold's year of rows holds only some 10,000 distinct Events, and a plain network learnt them by heart: of the next year's variance it kept next to nothing, less than principal components.
  With a dropout of a tenth of the hidden units it keeps at least as much as they do in every fold and at every size tried, at a cost only for 64 values in the largest fold (55% of the variance instead of 64%).
- Input noise, as in denoising autoencoders, and stopping on held-out sessions: both kept less than dropout.
- Plain returns, with the Typical move as one more feature: on the same company-days they lost as much over the five years as the unit does (0.02% apart), but more in four of them, and their 95% ranges missed by 2.0 to 3.3 points in the worst fifth of stocks by volatility, against 0.4 to 1.3 in the unit.
- More LightGBM settings than the twelve: with 24 others drawn from a grid of 225, the best on the tuning year changed the loss of the year after by 0.02%, and with 400 made-up content columns and 8 others by 0.05% at most, in either direction.
- Tests on every forecast instead of every session: forecasts made for one session share its news, so they are not independent observations; Gu, Kelly and Xiu (2020) average stocks' errors by period for the same reason.

## Consequences

- H4d joins the [Pre-registration](../preregistration.md), so the comparison must run as written there; a change after the freeze is post hoc.
- [Spec 11.3](../spec.md#113-models)'s rule that the product uses the model with the lowest loss now chooses among models that read the features themselves.
- The autoencoder needs PyTorch, an optional extra (`uv sync --extra autoencoder`), and trains in a process of its own, because PyTorch and LightGBM each bring an OpenMP runtime and macOS ends a process that loads both.
- It trains on the CPU, so the comparison needs no GPU: it runs on the tables the GPU runs leave, after the labels, the freeze and the outcomes.
- Coverage tests, like the loss comparisons, now take one number a session: with 30 forecasts a session that share news and volatility, Kupiec's test per forecast rejects a right 80% range 32% of the time instead of 5%.
