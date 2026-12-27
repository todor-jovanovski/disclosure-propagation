---
status: accepted
---

# A security's trades go to the companies whose claims on it are least contradicted, and a delisting needs the trading to stop

Free data has no table that says which company a ticker belonged to on a past day.
The first design gave each session to the company with the latest evidence of holding the ticker, and ended a company's Links once a delisting notice was followed by a deregistration.
Drawing NVIDIA's network in the app on 27 December 2026 showed Micron missing from it, and both rules turned out to be wrong for large firms.

## Decision

**Who holds a security** (`disprop.ownership`).
A claim is a company seen with the symbol the security traded under on that day, on an annual report's cover page or in SEC's ticker file, and a cover page that names other symbols only is a denial.
The holders are the sequence of companies that the fewest claims and denials contradict, found by dynamic programming, where every change of holder must settle a contradiction and a company can hardly hold a security before its first report.
Between two holders, the change falls on the end of the shares the new one had before, else on the old one's last report, else on the new one's first.
SEC's ticker file also rules out the companies it never gives a symbol that it gives to another.

**Which securities are a company's shares.**
While a company holds a security that its cover pages name as its shares, the others that they never do are none of its classes, and the issuer of an exchange-traded note still trading has issued every other security of its that no cover page names.

**When a company is delisted** (`disprop.delistings`).
A notice and a deregistration within four months of it are filed, and its shares have not traded for five sessions, until they trade again.
Each part is known on the day, so the delistings found from what was known at a moment equal those found from everything.

**Which day a ticker is asked for.**
SEC's file kept companies for years after they were gone, when another may trade under their symbol, so the prices of a company that stopped reporting are asked for as of two weeks before its end, and those of a symbol that first traded later as of that session.
A delisted company that no ticker source names is read for its symbol in its last annual report.

## What it corrects

- A company listed abroad or over the counter puts its symbol there on its cover page.
  AirXpanders, listed in Sydney as AXP, held American Express's trades from July 2017 to February 2020, and First Majestic Silver, Starcore, Nobilis and Loncor those of First Industrial, Boston Beer, National HealthCare and LINE.
- DuPont held Dow's trades from February 2020, and Credit Suisse's price from 2016 to 2018 was that of a note linked to volatility.
- Delisting notices cover single classes.
  Micron, JPMorgan, Procter & Gamble, Dell and some 210 others withdrew notes, warrants or a second listing, deregistered them and trade on, and lost every Link for good.

## Considered Options

- The latest evidence, as before: simple, but one wrong cover page takes a year of a large firm's trades.
- Trusting SEC's ticker file alone: it was a frozen list of 2015 until October 2019 and lags successions by a month.
- One change of holder at most: securities pass through three registrants in some reorganizations.
- A manual table of successions: a few hundred pairs decided by hand, which nobody could check or repeat.
- Dropping every disputed security: American Express, Dow, Cigna and Disney are among them.
- Buying a securities master: ruled out by the free-data constraint ([ADR-0003](0003-data-sources.md)).

## Consequences

- The rules use evidence from after a session to say who held a security on it, which is a fact about identity, not a forecast; whether a firm was delisted is dated by what was known on the day, because Links depend on it.
- The Universe and everything built on it were recomputed; the Gold set's sample is read from git and stays as drawn ([ADR-0023](0023-gold-set-in-git.md)).
- The [thesis notes](../thesis/notes.md) hold the numbers before and after.
