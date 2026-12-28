---
status: accepted
---

# A security's trades are put together from several answers, go to the companies whose claims on it are least contradicted, and end with a delisting only when the trading stops

Free data has no table that says which company a ticker belonged to on a past day.
The first design took Alpaca's answer to a ticker's query for the security's whole history, gave each session to the company with the latest evidence of holding the ticker, and ended a company's Links once a delisting notice was followed by a deregistration.
Drawing NVIDIA's network in the app on 27 December 2026 showed Micron missing from it, and all three rules turned out to be wrong for large firms.

## Decision

**What a security traded** (`disprop.histories`).
An answer is identified by its first trades, and is corrected in four ways:

- Under a symbol that a second company took, Alpaca strings the first one's trades before the second's, so two answers can begin alike.
  The shared beginning belongs to the one whose trading goes on first, and the other begins where they part.
- Where a share's identifier changed, as at a reverse split or a move to another country, answers are often cut, so the symbol's own trades complete them for as long as they run on without a pause of more than ten sessions.
- Each spell of trading without such a pause is a security, and a company is matched to every spell of a symbol during which it was listed with it and filed, not only to the one nearest its query's date.
  A spell that no answer holds counts from twenty sessions.
- A security whose trades a longer one carries is a repeat of it.

**Who holds a security** (`disprop.ownership`).
A claim is a company seen with the symbol the security traded under on that day, on an annual report's cover page or in SEC's ticker file, and a cover page that names other symbols only is a denial.
The holders are the sequence of companies that the fewest claims and denials contradict, found by dynamic programming, where every change of holder must settle a contradiction and a company can hardly hold a security before its first report.
Between two holders, the change falls on the end of the shares the new one had before, else on the day the security changed its symbol if the old one fell silent around it, as when a blank check merges, else on the old one's last report, else on the new one's first.
Where two securities carry the same trades, each belongs to the company with the latest evidence by then, or after a joint report to the one whose evidence goes on for longer.
SEC's ticker file also rules out the companies it never gives a symbol that it gives to another.

**Which securities are a company's shares.**
While a company holds a security that its cover pages name as its shares, the others that they never do are none of its classes, and the issuer of an exchange-traded note still trading has issued every other security of its that no cover page names.

**When a company is delisted** (`disprop.delistings`).
Its shares have not traded for five sessions and a delisting notice came from thirty days before the last one on, or without a notice they have not for sixty, until they trade again.
For a company whose trades the store does not hold, a notice and a deregistration within four months stand for it.
Each part is known on the day, so the delistings found from what was known at a moment equal those found from everything.

**Which day a ticker is asked for.**
SEC's file kept companies for years after they were gone, when another may trade under their symbol, so the prices of a company that stopped reporting are asked for as of two weeks before its end as well, and what the later date finds counts beside it only if it traded under the symbol while the company filed.
A symbol that nobody had traded under before the date is asked for as of its first session.
A delisted company that no ticker source names is read for its symbol in its last annual report.

## What it corrects

- Answers kept one spell of trading: Super Micro had no prices before its delisting of 2018, Core Scientific and Valaris none after their bankruptcies, and Sezzle a single day.
- Answers were cut: Rite Aid's began in April 2019, ArcelorMittal's and National Grid's in May 2017 and TC Energy's in May 2019, and Neogen's ended in September 2022.
- Two securities counted as one: old Dow Chemical, DuPont and Dow Inc., Hertz and Herc, ModusLink and MeridianLink.
- A company listed abroad or over the counter puts its symbol there on its cover page.
  AirXpanders, listed in Sydney as AXP, held American Express's trades from July 2017 to February 2020, and First Majestic Silver, Starcore, Nobilis and Loncor those of First Industrial, Boston Beer, National HealthCare and LINE.
- DuPont held Dow's trades from February 2020, and Credit Suisse's price from 2016 to 2018 was that of a note linked to volatility.
- Delisting notices cover single classes.
  Micron, JPMorgan, Procter & Gamble, Dell and some 210 others withdrew notes, warrants or a second listing, deregistered them and trade on, and lost every Link for good.

- Asking for a deregistration too would miss a third of the delistings: a bankrupt or acquired company with bonds in public hands goes on reporting without one, as SVB Financial, Baker Hughes and Smartsheet did, and its Links would stay open for up to 15 months.

## Considered Options

- Alpaca's answers as they come, one security each: simple, but they join companies that share a symbol and break those whose share's identifier changed.
- The symbols' own trades alone, without Alpaca's renames: every ticker change would need a record, and Alpaca's begin in 2019.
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
