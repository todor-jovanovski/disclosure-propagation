# Skeleton of the thesis

Status: draft of 27 December 2026, for the author's review.
Nothing is written out yet.
The layout and its reasons come from the [research on thesis writing](../research/thesis-writing.md), and the facts from the [notes](notes.md), whose chapters 1 to 10 have the same numbers as the chapters here.

## How to read it

Every chapter opens with its answer, and every section lists its points as the sentences its paragraphs will begin with.
Read alone, these sentences should tell the whole story; where they do not, the order is wrong.

- `[...]` stands for a number or a finding that does not exist yet.
- **Shows** names the figures and tables, which are numbered by chapter.
- **From** names where the facts are.
- **State** is *ready* when the section can be written today, *labels* when it waits for the hand-labeled sample, *GPU* when it waits for the full corpus, and *results* when it waits for the frozen plan and the outcomes.

## Questions for the author

1. **Language.** The text is planned in English, with a title and an abstract in Macedonian too. Does the mentor agree?
2. **Length.** About 105 pages, the usual size for a two-year program. For a limit of 80 pages, sections 3.3 to 3.6 and most of chapter 9 would move to appendices.
3. **The Macedonian title** is a first translation and needs your ear.
4. **Tool.** The chapters would be written as Markdown files in this repository and built into Word and PDF, so that every change can be reviewed and no number is typed twice. LaTeX or writing in Word directly are the alternatives.
5. **How much of the course projects** belongs here. Chapter 9 gives the app and its delivery ten pages, and the course documents hold the rest.

## The thesis in one page

**Title.** Does What a Company Discloses Shape How Its Suppliers, Customers and Competitors Are Repriced? Company Networks from SEC Filings and Calibrated Risk Forecasts

**Наслов.** Дали она што компанијата го објавува влијае врз тоа како пазарот повторно ги вреднува нејзините добавувачи, клиенти и конкуренти? Мрежи на компании од извештаите до SEC и калибрирани прогнози на ризикот

**The question.** When a company reports, does *what* it says decide how the stocks of its suppliers, customers and competitors move, or only how its own stock moved?

**The answer.** `[One sentence with the main number of chapter 6.]`

**Why it is hard.** Nobody publishes who depends on whom, day by day. Reports must be read as they were on the day. A language model trained later may already know what happened. And daily stock moves are mostly noise.

**What is new.** Networks from filings exist, and so do studies of returns along links. This thesis joins them with what the report says, tests the two together on a plan fixed in advance, and turns the result into ranges that are checked against what happens.

| Chapter | Question it answers | Pages |
|---|---|---|
| 1 Introduction | What is this about, and what comes out? | 6 |
| 2 Background and hypotheses | What is known, what is missing, what do I expect? | 14 |
| 3 Data | What was known, and when? | 13 |
| 4 The company network | Who depends on whom? (RQ1) | 12 |
| 5 What a report says | What kind of news is it? (RQ2) | 11 |
| 6 How news spreads | Does the kind of news decide who moves, and which way? (RQ3) | 12 |
| 7 Forecasting the impact | How far, and how sure? (RQ4) | 13 |
| 8 Can the results be trusted? | What else could explain them? | 7 |
| 9 The system | What does a person get from it? | 10 |
| 10 Discussion | What does it mean, and where does it end? | 5 |
| 11 Conclusion | What should the reader remember? | 2 |

## Front matter

- Title page: university, faculty, study program, title in both languages, candidate and index number, mentor, month and year.
- Апстракт and Abstract, one page each: the subject, the question, the method, the main findings, one implication; no citations; five keywords.
- Contents with three levels, list of figures, list of tables.
- Terms used in this thesis: the twelve that the text cannot do without (Source, Target, Event, Link, Supplier, Customer, Competitor, Transfer, Drift, Shock statement, Impact range, Coverage), each with one example, taken from the [glossary](../../CONTEXT.md).

---

## 1. Introduction

### 1.1 One report and the companies behind it

- On 28 April 2021 Ford told investors that it would build about 1.1 million fewer cars that year, because it could not get enough computer chips.
- Lear makes car seats, Ford is one of its largest customers, and fewer cars need fewer seats.
- The news was Ford's, and part of its cost was Lear's.
- That day Ford's stock moved `[x]%` against the market, and Lear's `[y]%`.
- A person who owned Lear had every reason to read Ford's report, and no tool that said so.

**Shows.** Figure 1.1: Ford, Lear and the link between them, with the sentence from Lear's annual report that states it.
**From.** Ford's 8-K of 28 April 2021; Lear's 10-K for 2020. **State.** Ready; the two moves need results.

### 1.2 The question

- When one company's news reaches another, does it matter what the news says?
- The simple view is that only the size of the first move matters: if Ford falls 9%, its suppliers fall a little.
- The other view is that the content decides: a shortage of parts hurts suppliers and may help competitors, while a lawsuit hurts nobody else.
- The two views give different answers for the same fall in price, and this thesis tests which one the data supports.
- Four smaller questions lead there: who depends on whom, what a report says, how the two together move prices, and how far the next move will go.

**From.** Spec 1.1. **State.** Ready.

### 1.3 What I find

- `[The network: size, accuracy, what others miss.]`
- `[The content: accuracy, and what it adds to the reaction of the company itself.]`
- `[The spread: the main finding, with its number and its uncertainty.]`
- `[The forecast: how often the ranges held, and what links and content added.]`

**State.** Results. Written last.

### 1.4 What is new

- Earlier studies follow *prices* along links; this one follows what the report *says*.
- The closest proposal of this idea was tested on simulated data only (Zhang 2026).
- Company networks drawn by language models have been measured, and not tested on returns (arXiv 2607.15640).
- Every hypothesis, model and test here was written down and frozen before any stock move was joined to a report.
- The data is free, the models are open and the code is public, so that the study can be repeated.

**From.** Spec 1.2, ADR-0015. **State.** Ready.

### 1.5 What this thesis does not claim

- It does not say what to buy or sell.
- *Risk* means how far a stock may move, up or down, and how often such ranges hold.
- Moves on the day of a report are prices catching up with news, and no profit is claimed from them.

**From.** ADR-0001. **State.** Ready.

### 1.6 The plan of the text

- One paragraph that tells the chapters as one story, not a list of them.

**State.** Written last.

---

## 2. Background and hypotheses

> **What this chapter says.** News travels between linked companies, and studies have measured it with prices. What the news says has been left out, and there are good reasons to think that it decides the direction.

### 2.1 How news reaches prices

- A stock's move has two parts: what the whole market did, and what is left, the *abnormal return*.
- Event studies measure that rest around the day of a report (MacKinlay 1997).
- Prices react within minutes and sometimes go on moving for weeks, which is called *drift* (Bernard and Thomas 1989).
- How well the results compare with what was expected explains part of the reaction, so any claim about content has to add to it.

**From.** Notes 2. **State.** Ready; the sources still have to be read again for exact claims.

### 2.2 How it reaches other companies

- One company's results move others in its industry (Foster 1981).
- Bankruptcies show both directions: rivals of a failing company fall when its trouble is theirs too, and gain when its customers come to them (Lang and Stulz 1992).
- Customers' returns predict their suppliers' returns, because few investors follow the link (Cohen and Frazzini 2008).
- Distress travels along the supply chain (Hertzel et al. 2008), and so do natural disasters, more so when the part is hard to replace (Barrot and Sauvagnat 2016).
- Links found through shared analysts explain much of this, which is the strongest doubt about any network of returns (Ali and Hirshleifer 2020).

**Shows.** Table 2.1: the studies, the links they use, and what they send along them; the last column, content, is empty.
**From.** [Scope research](../research/scope.md) 3.1 to 3.3. **State.** Ready.

### 2.3 Networks read from text

- Companies that describe similar products form networks without a direction (Hoberg and Phillips 2016).
- Language models can now read who supplies whom, with the sentence that says so.
- They also remember: a model asked about 2019 may answer with what it learnt later (Sarkar and Vafa 2024).
- So a model may read documents and must not be asked what it knows.

**From.** Scope research 3.4 to 3.6; ADR-0009. **State.** Ready.

### 2.4 Saying how sure one is

- A single forecast of a stock's move is wrong almost always; a range can be right as often as it promises.
- Quantile regression draws the lines of a range (Koenker and Bassett 1978).
- Conformal prediction corrects them by past misses, whatever the model (Romano et al. 2019), and can go on correcting them as markets change (Gibbs and Candès 2024).

**From.** Scope research 3.8; ADR-0014. **State.** Ready.

### 2.5 What a shock is, and where it should lead

- A report can bring several shocks: weaker demand, a shortage, higher costs, a cut in investment.
- Four things about a shock should decide its path: which quantity it is about, which way it moves, whether it is the company's own or its whole market's, and whether it is new.
- A shortage at one company should hurt its suppliers, who sell it less, and its customers, who wait, and help its competitors, who can deliver.
- A shortage in the whole market helps those competitors who can still deliver, because prices rise.
- These arguments fill a table of expected signs, some of them "no effect" and some "I do not know".

**Shows.** Figure 2.1: one shortage and four companies around it. Table 2.2: the sign matrix, with the reason for each cell.
**From.** Spec 7; ADR-0006; [pre-registration](../preregistration.md). **State.** Ready.

### 2.6 The hypotheses, fixed in advance

- Trying many tests and reporting the best is the easiest way to find something that is not there (Harvey, Liu and Zhu 2016).
- So the hypotheses, the models, the tests and every setting were frozen with a dated tag before any stock move was joined to a report.
- H1 is about the network, H2 about content and the company's own move, H3 about the spread, H4 about the forecast.
- Whatever comes out is reported, and anything added later is marked.

**Shows.** Table 2.3: the hypotheses, each in one plain sentence, with its test and its chapter.
**From.** Pre-registration; ADR-0015. **State.** Ready after the tag.

---

## 3. Data: what was known, and when

> **What this chapter says.** Every number in this study carries the moment it became public, and nothing is used before it. Getting that right for free data took more work than any model, and changed results that looked fine.

### 3.1 Sources

- Filings come from the SEC: annual reports say who depends on whom, and current reports bring the news.
- Prices come from Alpaca, daily from 2016, with companies that no longer exist.
- Everything is free, and the price is the work described in this chapter.

**Shows.** Table 3.1: sources, what each gives, from when, and its known errors.
**From.** ADR-0003; notes 3. **State.** Ready.

### 3.2 The moment a fact becomes known

- A report for March is filed in April, and corrected in June.
- So every row has two dates: the day it is about, and the moment it was public.
- An average filing carries its acceptance time to the second, and after 16:00 its news belongs to the next trading day.
- Tests cut all data at random moments, build every table again, and compare.

**Shows.** Figure 3.1: one fact on two time axes. **From.** Spec 3.3; ADR-0004. **State.** Ready.

### 3.3 Whose shares are these?

- No free source says which company traded under a symbol on a past day.
- In 2018 the symbol AXP was American Express in New York and AirXpanders in Sydney, and a careless match gave the first one's trades to the second.
- Alpaca's answer for DOW begins with old Dow Chemical's trades, which went on as DuPont, and continues with those of the new Dow.
- I treat every sighting of a symbol as a claim, and give a share to the companies whose claims are least contradicted.
- The corrections gave 742 companies 189,999 company-days back, among them years of Super Micro, Valaris and Rite Aid, and took 26,040 from companies that had carried another's trades.

**Shows.** Figure 3.2: who held AXP, by naive match and by claims. Table 3.2: errors found, how, and what they changed.
**From.** ADR-0029; notes 3. **State.** Ready.

### 3.4 The companies

- The study covers every US-listed operating company on the day, about 4,700 in 2017, 5,500 in 2022 and 5,200 in 2026.
- Those that failed or were bought are in it: prices were found for 98% of them.
- A company that fails loses more than its last price shows, so it gets the loss that studies of such delistings found (Shumway 1997).
- Banks that report to bank regulators only, such as First Republic, are missing.

**Shows.** Figure 3.3: companies per day, and the share of delisted ones found by year. **From.** Notes 3. **State.** Ready.

### 3.5 Events and the first day the market could react

- An Event is a results release, or one of eight kinds of serious news.
- Day 0 is the first session in which the market could trade on it.
- Most companies report before the market opens or after it closes, so the hour of filing decides Day 0.

**Shows.** Figure 3.4: filings by hour, and the sessions they belong to. Table 3.3: Events by kind and year.
**From.** Spec 4; ADR-0002. **State.** GPU: 6-K reports need the model.

### 3.6 Returns and outcomes

- A return adds back what a share received: dividends, splits, spun-off shares.
- The market model removes what the whole market did.
- Source reaction, Transfer and Drift are the three outcomes, over fixed days.

**Shows.** Figure 3.5: the days of an Event, from the estimation window to the end of Drift. **From.** Spec 4.3. **State.** Ready.

### 3.7 How the data was checked

- Four checks against independent sources found errors in the sources themselves, such as a night of wrong times in the SEC's own file.
- Looking at the app found what tests had missed: NVIDIA's network without Micron.

**Shows.** Table 3.4: the checks and what each found. **From.** Notes 3. **State.** Ready.

---

## 4. The company network

> **The answer to RQ1.** Annual reports name `[n]` links between `[n]` listed companies. On a hand-labeled sample `[p]%` of them are right and `[r]%` of those stated are found. `[s]%` are in none of the networks that others use.

### 4.1 From a report to a link

- Skyworks writes that Apple bought 59% of what it sold: a sentence like this is a link, with a direction and a weight.
- A program selects the passages that may hold one, and a language model reads them.
- The model must quote the sentence, and a program checks that the quote is there; an answer without its sentence is dropped.

**Shows.** Figure 4.1: one passage, the model's answer, and the link. **From.** Spec 5.1 to 5.3; ADR-0005. **State.** Ready.

### 4.2 Which company is meant

- "Apple" is easy, and "General Motors", "GM" and "GM Financial" are not one company.
- Names are matched as they were known on the day, and the model chooses among candidates or says none.
- "Customer A, 17% of revenue" stays unnamed, because guessing it from what a model remembers would bring the future in.

**From.** Spec 5.4, 5.5; ADR-0010. **State.** Ready.

### 4.3 Links live and end

- A link begins with the first report that states it and ends when neither company repeats it.
- Reports come once a year, so on any day the network is up to `[n]` months old.

**Shows.** Figure 4.2: links over time by kind, and by which side states them. **From.** Spec 5.6. **State.** GPU.

### 4.4 How accurate it is

- I labeled 50 annual reports by hand, a fifth of the items without seeing the model's answer.
- Precision, recall, and where the errors are.
- The model I use was chosen on a part of the sample that is not used again.

**Shows.** Table 4.1: precision, recall and F1 by kind of link and by period. Table 4.2: the models compared. Figure 4.3: typical errors, with quotes.
**From.** Spec 9; ADR-0011, 0012. **State.** Labels.

### 4.5 What it sees that others miss

- Industry codes put NVIDIA beside AMD and far from TSMC.
- `[Share of links outside each other network.]`
- Customers named in tagged data confirm `[p]%` of the supply links that can be checked.

**Shows.** Figure 4.4: overlap with industry codes, similar products and correlated returns. **From.** Spec 5.7; notes 4. **State.** GPU.

### 4.6 Do linked companies' sales move together? (H1)

- If the links are real, a customer's growth should show in its supplier's sales.
- `[Estimate for linked pairs, for matched unlinked pairs, and by dependency.]`

**Shows.** Table 4.3: the panel regression. Figure 4.5: a supplier's growth against its customer's. **From.** Pre-registration, H1. **State.** Results.

---

## 5. What a report says

> **The answer to RQ2.** A language model types the shocks in a report as I do in `[p]%` of cases. The types explain `[x]` more of the company's own move than the surprise in its numbers does.

### 5.1 A report as a list of shocks

- A results release has ten pages, and three or four things in it are news.
- Each becomes one statement: the quantity, the direction, whose it is, whether it has happened, how large, and whether it is new.
- The same sentence shows why two directions are needed: a cut in investment lowers a quantity and may please the market.

**Shows.** Figure 5.1: NVIDIA's release of 25 May 2022 as a list of shocks, with their quotes. Table 5.1: the eleven channels, each with an example.
**From.** Spec 6.3; ADR-0006. **State.** Ready; the figure needs the model's own output.

### 5.2 Reading without remembering

- The company's name, symbol and brands are hidden before the model reads.
- I then ask the model who it is: it names the company in `[p]%` of cases.
- That share is used in chapter 8 to see whether the results come from memory.

**Shows.** Figure 5.2: a passage before and after hiding. **From.** Spec 6.1; ADR-0009. **State.** Ready; the share needs the GPU.

### 5.3 New, or said before?

- Companies repeat themselves, and the market has heard it.
- Each statement is compared with what the company said in the reports before.

**From.** Spec 6.2; notes 5. **State.** Ready.

### 5.4 How accurate it is

- `[Agreement with my labels by field; where the model and I differ.]`
- `[How often I differ from myself, which is the most a model could reach.]`

**Shows.** Table 5.2: accuracy by field and by kind of report. **From.** Spec 9. **State.** Labels.

### 5.5 Does it explain the company's own move? (H2)

- The surprise in earnings and sales, and the change of guidance, come first.
- `[What the content adds to them.]`
- `[Repeated statements move prices less than new ones, by x.]`

**Shows.** Table 5.3: the company's move on surprise alone, and with content. Figure 5.3: the move by channel and direction.
**From.** Pre-registration, H2a and H2b. **State.** Results.

---

## 6. How news spreads

> **The answer to RQ3.** `[The main finding of the thesis: whether content decides the direction and size of the linked companies' moves once the first company's own move is known.]`

### 6.1 The comparison

- If all chip makers fall on the day NVIDIA reports, TSMC's fall says nothing about the link.
- So each linked company is compared with others of its industry and size, on the same day, that have no link to the reporting company.
- What is left can be the link, and chapter 8 looks for what else it can be.

**Shows.** Figure 6.1: one Event, its linked companies and their matches. **From.** Spec 10; ADR-0013, 0028. **State.** Ready.

### 6.2 Does anything spread? (H3a)

- `[Move of linked companies for each percent of the source's own move, by role.]`

**Shows.** Figure 6.2: average moves of suppliers, customers and competitors around Day 0, with their matches. **State.** Results.

### 6.3 Does it go where theory says? (H3b)

- `[Of n cells with an expected sign, how many have it, and how many survive the correction for many tests.]`
- `[The cells where I expected nothing.]`

**Shows.** Table 6.1: the sign matrix with estimates beside expectations. **State.** Results.

### 6.4 Does content matter beyond the first move? (H3c)

- This is the question of the title.
- `[Test of all content terms, and what they add to the fit.]`
- `[Two Events with the same fall and different content, and what their suppliers did.]`

**Shows.** Table 6.2: the model with the source's move alone, and with content. Figure 6.3: the same fall, by kind of news. **State.** Results.

### 6.5 Does dependence matter? (H3d)

- `[Suppliers that sell more to the company move more, by x for ten points of revenue.]`
- `[Shortages of parts that are hard to replace.]`

**Shows.** Figure 6.4: the effect by share of revenue. **State.** Results.

### 6.6 Does it go on for days? (H3e)

- `[Drift over 5 and 20 days.]`
- `[What is left after the cost of trading.]`

**Shows.** Figure 6.5: portfolios over time, before and after costs. **State.** Results.

---

## 7. Forecasting the impact

> **The answer to RQ4.** Ranges that promise 80% held `[p]%` of the time, and between `[a]` and `[b]%` in every group, including 2020 and 2022. Links and content made them `[x]%` better.

### 7.1 Explaining and forecasting are two tasks

- Chapter 6 looks back at all years at once; a forecast must be made with what was known on the day.
- Forecasts are made at three moments: before the report, at its release, and after the first reaction.

**Shows.** Figure 7.1: what is known at each moment. **From.** ADR-0004, 0013. **State.** Ready.

### 7.2 The model

- Trees are fitted to seven quantiles of the move, in units of each stock's Typical move: how far it moves in a day beyond the market, recent days weighing more.
- 495 numbers describe the two companies, the link, the content and the market.
- Each year from 2020 is forecast from the years before it.

**Shows.** Figure 7.2: training, calibration and test years. Table 7.1: the features by group. **From.** Spec 11. **State.** Ready.

### 7.3 Ranges that keep their promise (H4a)

- Past misses correct the ranges, by group and as time goes on.
- `[Coverage by year, market state, size and role.]`

**Shows.** Figure 7.3: promised against actual coverage. Figure 7.4: coverage over time through 2020 and 2022. **From.** Spec 12; ADR-0014. **State.** Results.

### 7.4 What links and content add (H4b)

- `[Loss without content, with tone alone, with other networks, with simpler models.]`

**Shows.** Table 7.2: loss by version, with tests. **State.** Results.

### 7.5 With and without an autoencoder (H4d)

- Trees like columns that each mean something, and an autoencoder mixes them; it may also remove noise.
- `[Loss on the features and on the latent values, and with principal components.]`
- Before any outcome, a check of the compression found that the network had learnt its rows by heart.

**Shows.** Figure 7.5: the two versions. Table 7.3: their losses. **From.** ADR-0027; the course document. **State.** Method ready; results.

### 7.6 From one stock to a portfolio (H4c)

- A person owns several stocks, and they move together.
- `[Coverage for random, one-sector and index-like portfolios.]`

**Shows.** Figure 7.6: coverage by kind of portfolio. **State.** Results.

### 7.7 What drives a forecast

- `[The features that matter most, and one forecast taken apart.]`

**Shows.** Figure 7.7: importance by group. **State.** Results.

---

## 8. Can the results be trusted?

> **What this chapter says.** `[Which of the threats below changed a result, and which did not.]`

### 8.1 Does the model remember the future? (HL)

- The models' knowledge ends in August 2024 at the latest, so reports from November 2024 on cannot be remembered.
- These two years were closed until everything was final, and opened once.
- `[Effects before and after, and for companies the model recognized.]`

**Shows.** Figure 8.1: the main effects before and after the cutoff. **From.** ADR-0007, 0009. **State.** Results.

### 8.2 Would any network do?

- A hundred networks with the same number of links and wrong partners show what chance gives.
- Random days without news show what the method finds where there is nothing to find.

**Shows.** Figure 8.2: the true estimate among a hundred false ones. **From.** Pre-registration. **State.** Results.

### 8.3 Other choices, same answer?

- `[Next day included, by size, small prices included, without companies with news of their own, finer industries.]`

**Shows.** Table 8.1: the main estimate under each choice. **State.** Results.

### 8.4 What the tests themselves can do

- A common test calls correct ranges wrong in 32% of cases when thirty forecasts share one day's news.
- Every test here counts days, not forecasts.

**From.** Notes 7. **State.** Ready.

---

## 9. The system

> **What this chapter says.** The study runs every day: a filing becomes ranges on a phone within `[n]` minutes, and the phone chooses when to say so.

### 9.1 From a filing to a phone

- The same code computes history and today, so the study and the product cannot drift apart.
- Each step names what it reads, and a read it did not name stops it.

**Shows.** Figure 9.1: the parts. Table 9.1: minutes from filing to phone. **From.** ADR-0016, 0017, 0019. **State.** Ready; times need the GPU machine.

### 9.2 The app

- Four screens answer four questions: how far, when, from where, and how often right.
- Every claim opens the sentence in the filing.

**Shows.** Figure 9.2: the four screens. Figure 9.3: one report in the app. **From.** The Smart Mobile Applications document. **State.** Ready.

### 9.3 The right moment

- A phone that rings for everything is switched off.
- The phone senses whether its user can listen and chooses among a notification, a digest and the widget, and learns from what the user does.

**Shows.** Figure 9.4: the same news in three situations. **From.** ADR-0024, 0025; the Ambient Intelligence document. **State.** Ready.

### 9.4 One season with one user

- `[Policies compared on the logged decisions.]`
- One participant shows that the method works, and not how people differ.

**Shows.** Table 9.2: the three policies. **State.** After the season.

### 9.5 Forecasts nobody could have changed

- Each live forecast is written down before its outcome, and its hash is published the same day.
- `[Coverage of the live forecasts.]`

**From.** ADR-0028. **State.** After the season.

---

## 10. Discussion

### 10.1 The question of the title, answered

- `[What the four answers say together, in one page.]`

### 10.2 What it changes

- For research: `[whether studies of links should read the news they follow]`.
- For a person with a portfolio: `[what a range with a source is worth]`.

### 10.3 Where it ends

- The network holds listed US companies and what they chose to disclose.
- One person labeled the sample.
- Days are coarse: other news of the same day mixes in.
- The model that reads is small, and a larger one would make fewer errors.

### 10.4 What I would do differently

- Look at the data on a screen in the first week, not in the last.

**From.** Spec 20; notes 10. **State.** Limits ready; the rest needs results.

---

## 11. Conclusion

- One page: the question, the answer, the number.
- Half a page: what comes next, such as minutes instead of days, private companies, and links of links.

**From.** [Future work](../future-work.md). **State.** Results.

---

## After the text

- References, in one style, each read by the author.
- Appendix A: the [annotation guide](../annotation-guide.md).
- Appendix B: the [pre-registration](../preregistration.md) as it was frozen, with what was added later marked.
- Appendix C: the language model's instructions.
- Appendix D: tables of every estimate behind chapters 4 to 8.
- Appendix E: how to repeat the study: data, code, commands, times.

## Order of writing

What can be written before the GPU runs is most of the first half:

1. Chapter 3, whose facts are fresh and whose numbers are final.
2. Chapter 2, with the sources read again.
3. The method sections: 4.1, 4.2, 5.1 to 5.3, 6.1, 7.1, 7.2, 8.4.
4. Chapter 9 without its field study.
5. After the labels: 4.4 and 5.4. After the GPU runs: 3.5, 4.3, 4.5.
6. After the results: 4.6, 5.5, chapters 6 to 8, then 10 and 11.
7. Chapter 1 and the abstracts, last.
