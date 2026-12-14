# Annotation guide

The rules by which the author labels the Gold set ([ADR-0012](adr/0012-gold-set.md), spec 9.1).
The labeling tool (`disprop gold label`) shows the rule of each field next to it, read from this file: every heading that names a field in backticks holds that field's rule, under its component's heading.
The rules are seeded from spec sections 5.1, 6.2, 6.3 and 6.6, which the Research model's prompts also follow, so labels and model outputs answer the same questions.
This guide is an appendix of the thesis, and each saved label records a digest of it, so a label can be traced to the rules it applied.

## General rules

- Label only what the text states; never add knowledge of your own about the companies, however well known.
- Copy every quote character for character from the text shown, at most one or two sentences; select it in the text and press "Use selection" rather than typing it.
  When the words that state a relationship are far from the name, as in a list, join the two parts with " ... ".
- A pre-fill is a proposal from a model, often wrong in its details: check every field against these rules, and add what it missed.
- Blind items show no pre-fill; label them exactly as the others.
- Use the note for doubt, an ambiguous rule or a case the rules do not cover; such notes decide which fields are coarsened before the full corpus runs.
- A saved label can be corrected later by saving the item again; the latest label counts, and the earlier one stays in the history.

## Annual reports (`annual_reports`)

Each item is one passage of an annual report: a paragraph, a list with its lead-in, or a table, with the heading it falls under.
Label every relationship between the filer and a named counterparty that the passage states, and every Unnamed dependency; save an empty label when it states none, since every passage of a report the filter selects is labeled.
Read the neighbouring passages for context, but label only what this passage states: a relationship stated in the next passage belongs to that passage's label.

### `relationships`

A Link record for each named counterparty that the passage states is a customer, a supplier or a competitor of the filer.
A counterparty with two roles, such as a supplier that also competes with the filer, gets one record for each role.
Only relationships the passage presents as current count: an ended, planned, possible or hypothetical relationship yields no record ("we may lose a customer", "we terminated our agreement with", "we expect to begin supplying").
Lenders, banks, underwriters, auditors, investors, acquirers, acquired companies, joint venture partners as such, regulators and standard bodies are not counterparties, nor are relationships between two other companies.
A counterparty is a named organization: the filer's own subsidiaries and segments, industries, and unnamed groups such as "automotive manufacturers" are not.

#### `counterparty`

The counterparty's name exactly as the passage writes it, such as "Apple" or "Taiwan Semiconductor Manufacturing Company Limited".

#### `role`

The counterparty's role towards the filer.
- `customer`: the filer sells to it, including through licensing its technology to it and when it resells the filer's products as a distributor, reseller or retailer.
- `supplier`: the filer buys from it, including contract manufacturers, foundries and licensors of what the filer uses.
- `competitor`: it sells into the same market as the filer.

#### `quote`

The text that states the relationship and names the counterparty, at most one sentence.

#### `flow`

What the Supplier provides (spec 5.1).
- `goods`: products, parts, materials or equipment the Customer uses or builds into its own products, including what a contract manufacturer or foundry makes for it.
- `services`: work the Supplier performs for the Customer, such as logistics, cloud computing, software as a service, engineering or maintenance.
- `ip_license`: patents, technology, software or brands licensed to the Customer.
- `distribution`: the Customer resells the Supplier's products, as a distributor, wholesaler, reseller or retailer.
- `unknown`: the passage does not say what flows.
- `not_applicable`: for competitors.

#### `revenue_share`

The percentage of the Supplier's revenue that comes from the Customer, as a number (59 for 59%), only when the passage states it: the most recent period's when several are stated, the bound when only a bound is stated ("more than 10%"); otherwise empty.

#### `supplier_dependency`

How much the Supplier relies on the Customer.
- `largest_customer`: the passage calls it the largest customer.
- `significant_customer`: the passage calls it significant, major or key, or states a revenue share.
- `mentioned`: otherwise.
- `not_applicable`: for competitors.

#### `customer_dependency`

How much the Customer relies on the Supplier.
- `sole_source`: the sole or single source.
- `limited_sources`: one of a limited number or a few sources.
- `one_of_several`: one of several or many sources.
- `mentioned`: otherwise.
- `not_applicable`: for competitors.

#### `specificity`

How hard what flows is to replace, judged only from words in the passage (Input specificity).
- `specific`: the passage calls it custom, customized, proprietary, sole-source or single-source, from a qualified supplier, subject to lengthy qualification, or designed for the Customer.
- `generic`: the passage calls it a commodity, standard, readily available, or available from multiple sources.
- `unknown`: otherwise, which applies to most records.
- `not_applicable`: for competitors.

#### `prominence`

For competitors: `principal` when the passage calls it a principal, main, primary or key competitor, otherwise `listed`; `not_applicable` for Supply.

### `unnamed_dependencies`

A disclosed reliance on a customer or supplier whose identity the passage does not give, such as "Customer A accounted for 17% of revenue" or "one customer accounted for more than 10% of net sales"; "two customers accounted for 15% and 12%" gives two.
A group such as "our ten largest customers", a counterparty the same passage names, and a general statement that the filer depends on suppliers are not Unnamed dependencies.

#### `role`

`customer` when the filer sells to the unnamed counterparty, `supplier` when it buys from it.

#### `label`

The words the passage uses for the counterparty, such as "Customer A" or "one customer".

#### `share`

The stated percentage as a number, chosen as for `revenue_share`, or empty.

#### `share_of`

What the share is of: `revenue`, `purchases`, `receivables`, `other` or `not_stated`.

#### `quote`

The text that states the reliance, at most one sentence.

### `rejected`

Link records that a candidate Research model found in the passage and that match no relationship of the label, once the author has reviewed them and found that the passage does not state them; the review panel fills it.
A candidate's record that the passage does state is added to `relationships` instead, since the labels missed it, and recall is measured against the relationships so pooled (ADR-0012).

#### `counterparty`

The counterparty as the candidate's record names it.

#### `role`

The role the candidate's record gives it.

## 6-K classification (`six_k`)

Each item is a report a foreign private issuer filed on Form 6-K; the tool shows its cover and exhibits.

### `releases_results_or_guidance`

Yes when the filing releases new information about the filer's own results or outlook (spec 4.1 and 6.6):
- financial or operating results for a completed period, whether a quarter, a half-year, a full year or a month, such as revenue, profit, earnings per share, monthly revenue or vehicle deliveries, including preliminary results; or
- new or changed guidance for a coming period, such as expected revenue, margins or earnings.

No for results the filing says were released before and now furnishes again (presentations, transcripts, annual reports of results already released), resolutions of a board or a shareholders' meeting that approve financial statements already released, notices of a coming results date, call or meeting, dividend, buyback or governance notices, and other companies' results.

### `quote`

The sentence that releases the results or the guidance, such as the release's headline; empty when the answer is no.

## CEO and CFO changes (`officer_change`)

Each item is a Form 8-K whose only Event item is 5.02.

### `officer_change`

Yes when the filing reports that the filer's chief executive officer or chief financial officer leaves the office or that someone is appointed to it, including interim appointments, retirements, resignations, terminations and deaths, and departures announced to take effect later.
No for changes of other officers or of directors only, a chief executive or chief financial officer who keeps the office while taking or leaving another title such as chairman, and compensation or contract changes without a departure or appointment.
A principal executive or principal financial officer counts as the chief executive or chief financial officer.

### `quote`

The sentence that reports the change; empty when the answer is no.

## Shock cards (`shock_cards`)

Each item is one disclosure: an 8-K's body and press releases, or a 6-K's cover and exhibits.
Label what it says per Channel, as entries; the tool lists the Source's earlier disclosures, for Novelty.

### `is_event`

Whether the disclosure is an Event on its own: always yes for an 8-K with Item 2.02 or another item that is material by definition; for a 6-K, yes only when it releases new results or guidance, by the rule of the 6-K classification; for an 8-K whose only Event item is 5.02, yes only when it changes the CEO or CFO.
When the answer is no, save without entries, and the tool moves on to the next disclosure of the reserve.

### `release_kind`

For an Earnings Event (spec 4.1):
- `scheduled_release`: the regular release of a completed fiscal period's results (a quarter, a half-year or a year), usually with financial statements.
- `preliminary_release`: results of a completed fiscal period announced before their regular release, often called preliminary, expected or a business update, usually as ranges or partial figures.
- `update`: no new results of a completed fiscal period, such as guidance alone, monthly or delivery figures, earlier periods recast, or other news.

`not_applicable` for a Material Event, and when the disclosure is not an Event.

### `entries`

One entry for each combination of Channel, Quantity direction, Scope and timing among the disclosure's economic claims (spec 6.3).
A claim is how a quantity of one Channel has moved, stands or is expected to move, or an event such as an acquisition, a restatement or a change of chief executive.
A sentence with two claims, such as revenue up on demand and margin down on costs, contributes to two entries.
Skip legal disclaimers, descriptions of what the filer does, call and webcast logistics, definitions of measures, routine dividends at an unchanged rate, and figures repeated without a claim.
Several claims with the same Channel, direction, Scope and timing make one entry: its Novelty is new if any of them is new, else changed if any is changed, else reiterated, and its quote is the clearest of them.

#### `channel`

The economic quantity the claim is about, from the Source's perspective:
- `demand`: demand for the Source's products, including orders, bookings, backlog, sales volumes and reported revenue unless the text attributes it to prices or to supply; destocking by the Source's customers is demand down.
- `supply`: the Source's ability to produce or deliver; shortages, disruptions and production cuts are down.
- `input_cost`: the cost of the Source's inputs, such as materials, components, labor, energy and freight.
- `pricing`: the Source's selling prices.
- `inventory`: the Source's own inventory.
- `investment`: the Source's capital and research spending.
- `financial_condition`: the Source's financial health: profit without a stated cause, liquidity, leverage, cash flow, credit ratings, and raised or cut dividends and buybacks.
- `corporate_control`: changes in ownership or perimeter: being acquired, acquiring, divesting or spinning off.
- `reporting_integrity`: restatements, non-reliance on financial statements, material weaknesses or irregularities.
- `regulation`: regulatory burden on the Source, such as rules, tariffs, sanctions, export controls, withheld approvals and fines.
- `idiosyncratic`: management changes, one-off legal items and firm-specific incidents such as a cyberattack or a fire.

A change in profit or margin that the text attributes to a cause is typed by that cause: a margin squeezed by material costs is input cost up.

#### `quantity_direction`

How the Channel's quantity moves, whether or not that is good for the Source: `up` means more demand, more capacity, higher input costs, higher prices, an inventory build, more spending, a healthier financial condition, or a more restrictive or costly regulation.
`not_applicable` for Corporate control, Reporting integrity and Idiosyncratic claims.

#### `scope`

- `market_wide`: only when the text attributes the cause to the industry, the end market, customers' markets or a named input market.
- `economy_wide`: only when it attributes the cause to macroeconomic conditions.
- `firm_specific`: otherwise.

#### `timing`

`forward_looking` when the claim concerns future periods, including guidance; otherwise `realized`.

#### `novelty`

Against the Source's earlier disclosures since and including its previous scheduled release, at most 400 days back, of those accepted before this one:
- `new`: no earlier claim is on the same Channel and subject;
- `changed`: the latest earlier claim on the same Channel and subject differs in direction, magnitude or value;
- `reiterated`: otherwise.

#### `control_subtype`

For Corporate control: `acquired` (the Source is being acquired), `acquirer` (the Source acquires), `divestiture` or `spin_off`; otherwise `not_applicable`.

#### `quote`

The sentence that states the claim, or the clearest of several.

## Link audit (`link_audit`)

Each item is one counterparty name in one passage, as an extracted Link record found it; the record's role and attributes are not shown.
Label every relationship the passage states between the filer and that counterparty, by the rules of the annual reports, or none when it states none; then name the company.

### `relationships`

The relationships with this counterparty only, each labeled as in the annual reports.

### `entity`

The counterparty's SEC CIK when it is a company with SEC filings, `external` when it has none (an External entity), or empty when unsure; the tool lists the candidates entity resolution offered.

## Statement audit (`statement_audit`)

Each item is one quoted claim of a disclosure, as an extracted Shock statement found it; the statement's fields are not shown.

### `is_statement`

Whether the quote states an economic claim by the rules of the Shock card entries; when it does not, leave the other fields empty.

### `tone`

Whether the claim bears positively or negatively on the Source's value.

### `magnitude`

- `major`: a stated change of at least 10%, a guidance midpoint moving at least 5%, or a claim the text calls significant or material.
- `moderate`: a stated change of 3% to 10%.
- `minor`: otherwise.

The claim's Channel, Quantity direction, Scope, timing and Corporate control subtype follow the Shock card rules.

## Notes (`note`)

Anything the label leaves unsaid: a doubt, an ambiguous rule, or a case the rules do not cover.
