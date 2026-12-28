// Formatting and the product-language display rules (ADR-0018, ADR-0020): outputs are Expected
// impacts, ranges, upside, downside and exposure, never advice to buy or sell or a price target.
import type { components } from './schema.ts';

export type Company = components['schemas']['Company'];
export type Range = components['schemas']['Range'];
export type Event = components['schemas']['Event'];
export type Relation = components['schemas']['CalendarEntry']['relation'];
export type Link = components['schemas']['Link'];
export type LinkRole = Link['role'];
export type ShockStatement = components['schemas']['ShockStatement'];
export type ReportedFigure = components['schemas']['ReportedFigure'];
export type Guidance = components['schemas']['Guidance'];
export type ReleaseKind = NonNullable<components['schemas']['ShockCard']['release_kind']>;

const percent = new Intl.NumberFormat('en-US', {
  style: 'percent',
  minimumFractionDigits: 1,
  maximumFractionDigits: 1,
});
const money = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  maximumFractionDigits: 0,
});
const price = new Intl.NumberFormat('en-US', {
  style: 'currency',
  currency: 'USD',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});
const day = new Intl.DateTimeFormat('en-US', {
  weekday: 'short',
  month: 'short',
  day: 'numeric',
  year: 'numeric',
  timeZone: 'UTC',
});
const shortDay = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  timeZone: 'UTC',
});
const weekday = new Intl.DateTimeFormat('en-US', { weekday: 'short', timeZone: 'UTC' });
const weight = new Intl.NumberFormat('en-US', { style: 'percent', maximumFractionDigits: 0 });
const moment = new Intl.DateTimeFormat('en-US', {
  month: 'short',
  day: 'numeric',
  year: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
});

function signed(text: string, value: number): string {
  return value > 0 ? `+${text}` : text;
}

/** A return such as 0.0163 as "+1.6%". */
export function formatReturn(value: number): string {
  return signed(percent.format(value), value);
}

export function formatMoney(value: number): string {
  return money.format(value);
}

export function formatPrice(value: number): string {
  return price.format(value);
}

/** A holding's share of the portfolio's value, such as 0.234 as "23%". */
export function formatWeight(value: number): string {
  return weight.format(value);
}

/** A range of returns: "±1.6%" when it is symmetric, otherwise "-1.2% to +2.0%". */
export function formatRange(range: Range): string {
  if (isSymmetric(range)) return `±${percent.format(range.upper)}`;
  return `${formatReturn(range.lower)} to ${formatReturn(range.upper)}`;
}

/** A range of returns on a position's value: "±$252" or "-$100 to +$300". */
export function formatMoneyRange(range: Range, value: number): string {
  if (isSymmetric(range)) return `±${money.format(range.upper * value)}`;
  const lower = range.lower * value;
  const upper = range.upper * value;
  return `${signed(money.format(lower), lower)} to ${signed(money.format(upper), upper)}`;
}

function isSymmetric(range: Range): boolean {
  return Math.abs(range.lower + range.upper) < 1e-12;
}

/** "80% Baseline range" or "95% stress range"; the 95% Impact range is the stress range. */
export function rangeName(range: Range): string {
  const coverage = `${Math.round(range.coverage * 100)}%`;
  if (range.kind === 'impact') {
    return range.coverage >= 0.95 ? `${coverage} stress range` : `${coverage} Impact range`;
  }
  return `${coverage} Baseline range`;
}

export function horizonName(days: number): string {
  return days === 1 ? 'next trading day' : `next ${days} trading days`;
}

/** The range for a horizon and coverage, if the list has it. */
export function findRange(ranges: Range[], horizonDays: number, coverage: number) {
  return ranges.find(
    (range) => range.horizon_days === horizonDays && Math.abs(range.coverage - coverage) < 1e-9
  );
}

export const MATERIAL_KIND_NAMES: Record<string, string> = {
  bankruptcy: 'Bankruptcy',
  cybersecurity_incident: 'Cybersecurity incident',
  exit_costs: 'Exit or disposal costs',
  impairment: 'Impairment',
  non_reliance: 'Restatement',
  officer_change: 'Change of CEO or CFO',
};

export const RELATION_NAMES: Record<Relation, string> = {
  holding: 'Held',
  watchlist: 'Watched',
  linked: 'Linked',
  moves_with: 'Moves with',
};

/** What the other firm of a Link is to the firm it is seen from. */
export const ROLE_NAMES: Record<LinkRole, { one: string; many: string }> = {
  customer: { one: 'Customer', many: 'Customers' },
  supplier: { one: 'Supplier', many: 'Suppliers' },
  competitor: { one: 'Competitor', many: 'Competitors' },
};

const FLOW_NAMES: Record<Link['flow'], string | null> = {
  goods: 'goods',
  services: 'services',
  ip_license: 'licensed IP',
  distribution: 'distribution',
  unknown: null,
  not_applicable: null,
};

/** How much a Link matters to the firm it is seen from, as its filings state it: "30% of
 * revenue", "Sole source of goods" or "Principal competitor". */
export function linkStrength(link: Link): string {
  const flow = FLOW_NAMES[link.flow];
  if (link.role === 'customer') {
    if (link.revenue_share !== null) return `${weight.format(link.revenue_share)} of revenue`;
    const named = {
      largest_customer: 'Largest customer',
      significant_customer: 'Significant customer',
      mentioned: 'Named customer',
      not_applicable: 'Named customer',
    }[link.supplier_dependency];
    return flow ? `${named}, buys ${flow}` : named;
  }
  if (link.role === 'supplier') {
    const named = {
      sole_source: 'Sole source',
      limited_sources: 'One of a few sources',
      one_of_several: 'One of several sources',
      mentioned: 'Named supplier',
      not_applicable: 'Named supplier',
    }[link.customer_dependency];
    const specific = link.specificity === 'specific' ? ', made to order' : '';
    return flow ? `${named} of ${flow}${specific}` : `${named}${specific}`;
  }
  return link.prominence === 'principal' ? 'Principal competitor' : 'Named among competitors';
}

export const CHANNEL_NAMES: Record<ShockStatement['channel'], string> = {
  demand: 'Demand',
  supply: 'Supply',
  input_cost: 'Input cost',
  pricing: 'Pricing',
  inventory: 'Inventory',
  investment: 'Investment',
  financial_condition: 'Financial condition',
  corporate_control: 'Corporate control',
  reporting_integrity: 'Reporting integrity',
  regulation: 'Regulation',
  idiosyncratic: 'Idiosyncratic',
};

export const NOVELTY_NAMES: Record<NonNullable<ShockStatement['novelty']>, string> = {
  new: 'New',
  changed: 'Changed',
  reiterated: 'Reiterated',
};

export const SCOPE_NAMES: Record<ShockStatement['scope'], string> = {
  firm_specific: 'Firm-specific',
  market_wide: 'Market-wide',
  economy_wide: 'Economy-wide',
};

export const MAGNITUDE_NAMES: Record<ShockStatement['magnitude'], string> = {
  minor: 'Minor',
  moderate: 'Moderate',
  major: 'Major',
};

export const RELEASE_KIND_NAMES: Record<ReleaseKind, string> = {
  scheduled_release: 'Scheduled release',
  preliminary_release: 'Preliminary release',
  update: 'Update',
};

/** A statement's Channel with the way its quantity moves: "Demand ↑". */
export function channelMove(statement: ShockStatement): string {
  const arrow = { up: ' ↑', down: ' ↓', not_applicable: '' }[statement.quantity_direction];
  return `${CHANNEL_NAMES[statement.channel]}${arrow}`;
}

const FIGURE_ITEM_NAMES: Record<string, string> = {
  eps_diluted_gaap: 'Diluted EPS (GAAP)',
  eps_adjusted: 'Adjusted EPS',
  revenue: 'Revenue',
  gross_margin: 'Gross margin',
  operating_margin: 'Operating margin',
  operating_income: 'Operating income',
  free_cash_flow: 'Free cash flow',
  capital_expenditures: 'Capital expenditures',
  other: 'Other',
};

const PERIOD_NAMES: Record<ReportedFigure['period'], string> = {
  quarter: 'Quarter',
  half_year: 'Half year',
  nine_months: 'Nine months',
  full_year: 'Year',
  month: 'Month',
};

export function figureName(item: string): string {
  return FIGURE_ITEM_NAMES[item] ?? item;
}

/** "Quarter to Jun 30, 2022". */
export function figurePeriod(figure: ReportedFigure): string {
  const name = PERIOD_NAMES[figure.period];
  return figure.period_end
    ? `${name} to ${formatShortDate(figure.period_end)}, ${figure.period_end.slice(0, 4)}`
    : name;
}

const SCALE_WORDS: Record<ReportedFigure['scale'], string> = {
  units: '',
  thousands: ' thousand',
  millions: ' million',
  billions: ' billion',
};

/** A figure as the disclosure writes it, with its currency and scale: "$1.25", "$4,200 million". */
export function formatFigure(
  text: string,
  scale: ReportedFigure['scale'],
  currency: string
): string {
  const symbol = currency === 'USD' ? '$' : '';
  const negative = /^\(.*\)$/.test(text.trim());
  const digits = negative ? text.trim().slice(1, -1) : text.trim();
  const suffix = symbol ? '' : ` ${currency}`;
  return `${negative ? '-' : ''}${symbol}${digits}${SCALE_WORDS[scale]}${suffix}`;
}

/** Guidance as a range of figures, a single figure, or its withdrawal; a range names its scale
 * once, "$4,300 to $4,500 million". */
export function formatGuidance(guidance: Guidance): string {
  if (guidance.status === 'withdrawn') return 'Withdrawn';
  const show = (text: string) =>
    guidance.percent ? `${text}%` : formatFigure(text, guidance.scale, guidance.currency);
  const { low_text: low, high_text: high } = guidance;
  if (!low || !high || low === high) return show(low ?? high ?? '');
  const from = show(low);
  const words = guidance.percent ? '' : SCALE_WORDS[guidance.scale];
  return `${words && from.endsWith(words) ? from.slice(0, -words.length) : from} to ${show(high)}`;
}

/** A calendar date from the API ("2026-12-14") as "Mon, Dec 14, 2026". */
export function formatDate(isoDate: string): string {
  return day.format(new Date(`${isoDate}T00:00:00Z`));
}

/** A calendar date from the API as "Dec 14". */
export function formatShortDate(isoDate: string): string {
  return shortDay.format(new Date(`${isoDate}T00:00:00Z`));
}

/** A calendar date from the API as its weekday, "Mon". */
export function formatWeekday(isoDate: string): string {
  return weekday.format(new Date(`${isoDate}T00:00:00Z`));
}

const DAY_MS = 86_400_000;

/** How far a calendar date lies after a moment's date: "today", "tomorrow" or "in 12 days". */
export function formatDaysUntil(isoDate: string, isoMoment: string): string {
  const from = Date.parse(`${isoMoment.slice(0, 10)}T00:00:00Z`);
  const days = Math.round((Date.parse(`${isoDate}T00:00:00Z`) - from) / DAY_MS);
  if (days <= 0) return 'today';
  return days === 1 ? 'tomorrow' : `in ${days} days`;
}

/** A moment from the API in the device's time zone. */
export function formatMoment(isoMoment: string): string {
  return moment.format(new Date(isoMoment));
}

// SEC's records end some names with the state of incorporation, or a word, between slashes, which
// tells apart filers of the same name: "DIODES INC /DEL/", "NVIDIA CORP/CA", "US BANCORP \DE\".
const STATE_SUFFIX = /\s*[/\\](?:\s*[A-Z]{2,3}\s*[/\\]?)?$/;
// Legal forms as they are written, and brands whose capitals no rule gives back.
const LEGAL_FORMS: Record<string, string> = {
  INC: 'Inc',
  CORP: 'Corp',
  CO: 'Co',
  LTD: 'Ltd',
  PLC: 'plc',
};
const BRANDS: Record<string, string> = {
  CONOCOPHILLIPS: 'ConocoPhillips',
  FEDEX: 'FedEx',
  JPMORGAN: 'JPMorgan',
  MCDONALDS: 'McDonald’s',
  MERCADOLIBRE: 'MercadoLibre',
  NEXTERA: 'NextEra',
  NVIDIA: 'NVIDIA',
  PEPSICO: 'PepsiCo',
  UNITEDHEALTH: 'UnitedHealth',
};
// Words of up to three letters are taken for abbreviations but for these.
const SHORT_WORDS = new Set(
  (
    'AIR AND ARM ART BAY BIG BOX CAR DE DU FOR FOX GAS HOT ICE KEY LA LAM LE NEW OF OIL OLD ON ONE ' +
    'OUT PET RED RIO SEA SIX SKY SUN THE TO TOP TOY TWO WAY'
  ).split(' ')
);
const SMALL_WORDS = /^(?:Of|And|The|For|De|Du|La|Le|On|To)$/;
const LEGAL_END =
  /[\s,]+(?:inc|corp|co|ltd|plc|llc|l\.?p|n\.?v|s\.?a|ag|se|corporation|company|limited)\.?$/i;

/** One word of a name written in capitals, as it is usually written: an abbreviation stays, and
 * so does a word equal to the ticker. */
function readableWord(word: string, symbol: string | null): string {
  const bare = word.replace(/[.,]+$/, '');
  const written = LEGAL_FORMS[bare] ?? BRANDS[bare];
  if (written) return word.replace(bare, written);
  const letters = word.replace(/[^A-Z]/g, '');
  const abbreviation =
    /[&\d]|\.[A-Z]/.test(word) ||
    (!SHORT_WORDS.has(letters) &&
      (bare === symbol || !/[AEIOUY]/.test(letters) || letters.length <= 3));
  if (abbreviation) return word;
  return word
    .toLowerCase()
    .replace(
      /(^|[-/(])(mc)?(\p{L})/gu,
      (_, before: string, mc: string | undefined, letter: string) =>
        mc ? `${before}Mc${letter.toUpperCase()}` : `${before}${letter.toUpperCase()}`
    );
}

/** A company's name as it reads: without what SEC adds to tell filers apart, and not in capitals;
 * or what else is known of it. */
export function displayName(company: Company): string {
  const name = company.name?.replace(STATE_SUFFIX, '').trim();
  if (!name) return company.symbol || `CIK ${company.cik}`;
  const own = name.replace(LEGAL_END, '');
  if (own !== own.toUpperCase()) return name;
  const words = name.split(/\s+/).map((word, index) => {
    // A legal form SEC already writes as it reads.
    if (word !== word.toUpperCase()) return word;
    if (index > 0 && word === 'COM') return '.com';
    const read = readableWord(word, company.symbol);
    return index > 0 && SMALL_WORDS.test(read) ? read.toLowerCase() : read;
  });
  return words.join(' ').replace(' .com', '.com');
}

/** The name people say: "Apple" for Apple Inc., "Amazon" for Amazon.com Inc. */
export function shortName(company: Company): string {
  let name = displayName(company);
  for (let shorter = name.replace(LEGAL_END, ''); shorter !== name;) {
    // "Deere & Co" is not "Deere &".
    if (!shorter || /&$/.test(shorter)) break;
    name = shorter;
    shorter = name.replace(LEGAL_END, '');
  }
  return name.replace(/\.com$/, '');
}

/** A company's ticker, or what else is known of it. */
export function companySymbol(company: Company): string {
  return company.symbol ?? `CIK ${company.cik}`;
}

export type Forecast = components['schemas']['Forecast'];
export type Driver = components['schemas']['Driver'];
export type Coverage = components['schemas']['Coverage'];
export type UpcomingEvent = components['schemas']['UpcomingEvent'];

const count = new Intl.NumberFormat('en-US');
// Hermes ignores Intl's compact notation, so amounts are scaled here.
const COMPACT_SCALES: [number, string][] = [
  [1e12, 'T'],
  [1e9, 'B'],
  [1e6, 'M'],
];

/** A count such as 1234567 as "1,234,567". */
export function formatCount(value: number): string {
  return count.format(value);
}

/** An amount of dollars in few characters, "$4.3B", for estimates of revenue. */
export function formatCompactMoney(value: number): string {
  const [size, suffix] = COMPACT_SCALES.find(([scale]) => value >= scale) ?? [1, ''];
  const digits = value / size;
  return `$${count.format(Number(digits.toFixed(digits < 100 ? 1 : 0)))}${suffix}`;
}

/** A signed amount of dollars: "+$120", "-$85". */
export function formatSignedMoney(value: number): string {
  return signed(money.format(value), value);
}

/** What a range says of its subject, "your portfolio" or a company, as a sentence: an 80% range
 * holds four times in five. With a value, in money. */
export function rangeSentence(subject: string, range: Range, value?: number | null): string {
  const often = range.horizon_days === 1 ? 'Four days in five' : 'Four times in five';
  const when =
    range.horizon_days === 1
      ? 'by the next close'
      : `over the next ${range.horizon_days} trading days`;
  const show = (part: number) => (value ? money.format(Math.abs(part) * value) : bare(part));
  if (isSymmetric(range))
    return `${often}, ${subject} moves less than ${show(range.upper)} either way ${when}.`;
  const ends = value
    ? formatMoneyRange(range, value).replace(' to ', ' and ')
    : `${formatReturn(range.lower)} and ${formatReturn(range.upper)}`;
  return `${often}, ${subject} moves between ${ends} ${when}.`;
}

function bare(value: number): string {
  return percent.format(Math.abs(value));
}

/** How a range has held, against what it promises: "79.7% held, 80% promised". */
export function coverageSentence(coverage: Coverage): string {
  if (coverage.coverage === null) return 'Too few have ended to say how often they hold.';
  const promised = weight.format(coverage.nominal);
  return `${percent.format(coverage.coverage)} of ${formatCount(coverage.ranges)} held, ${promised} promised`;
}

const OUTCOME_NAMES: Record<Forecast['outcome'], string> = {
  source_reaction: 'Its own reaction',
  transfer: 'Reaction to this Event',
  drift_5: 'The 5 trading days after',
  drift_20: 'The 20 trading days after',
};
const MOMENT_NAMES: Record<Forecast['moment'], string> = {
  pre_event: 'Before the release',
  release: 'At the release',
  post_reaction: 'After the reaction',
};

export function outcomeName(outcome: Forecast['outcome']): string {
  return OUTCOME_NAMES[outcome];
}

export function momentName(predictionMoment: Forecast['moment']): string {
  return MOMENT_NAMES[predictionMoment];
}

/** A forecast's 80% or 95% range in the shape every range has. */
export function forecastRange(forecast: Forecast, coverage: 0.8 | 0.95 = 0.8): Range {
  const inner = coverage === 0.8;
  return {
    kind: 'impact',
    horizon_days: { source_reaction: 1, transfer: 1, drift_5: 5, drift_20: 20 }[forecast.outcome],
    coverage,
    lower: inner ? forecast.lower_80 : forecast.lower_95,
    upper: inner ? forecast.upper_80 : forecast.upper_95,
    expected: forecast.expected,
  };
}

/** Whether a forecast's outcome fell inside its 80% range, or null while it is unknown. */
export function forecastHeld(forecast: Forecast): boolean | null {
  if (forecast.realized === null) return null;
  return forecast.realized >= forecast.lower_80 && forecast.realized <= forecast.upper_80;
}

const FIRM_FEATURES: Record<string, string> = {
  log_market_cap: 'size',
  size_group: 'size',
  beta: 'sensitivity to the market',
  total_vol_60: 'recent volatility',
  idiosyncratic_vol_60: 'volatility of its own',
  typical_move: 'typical daily move',
  amihud_60: 'thin trading',
  log_dollar_volume_60: 'trading volume',
  past_reaction: 'past reactions to its releases',
  past_reactions: 'number of past releases',
};
const FEATURES: Record<string, string> = {
  vix: 'Expected market volatility (VIX)',
  market_vol_20: 'Recent market volatility',
  weekly_events: 'How busy the week is',
  weekday: 'Day of the week',
  month: 'Month of the year',
  pre_holiday: 'A holiday follows',
  filing_lag: 'Time from the event to its filing',
  event_earnings: 'Whether it is an Earnings Event',
  statements: 'How much the disclosure says',
  sue: 'Earnings surprise',
  revenue_surprise: 'Revenue surprise',
  guidance_initiated: 'New guidance',
  guidance_withdrawn: 'Withdrawn guidance',
  source_reaction: 'How the source moved',
  target_reaction: 'How it moved that day',
  own_event: 'A release of its own that day',
  target_links: 'How many companies it is linked to',
  target_unnamed_share: 'Reliance on an unnamed customer',
  target_past_transfer: 'How it moved with this source before',
  target_past_transfer_size: 'How much it moved with this source before',
  target_past_transfers: 'How often this source reached it before',
  revenue_share: 'Share of revenue from the other firm',
  supplier_dependency: 'How much the supplier depends on it',
  customer_dependency: 'How much the customer depends on it',
  specificity: 'How specific the goods are',
  prominence: 'How directly they compete',
  link_reports: 'How often filings state the link',
  link_age_days: 'Age of the link',
  disclosed_by_source: 'The source states the link',
  disclosed_by_target: 'It states the link itself',
  mentions: 'Whether the disclosure names it',
  mentions_at_release: 'Whether the disclosure names it',
  same_sic3: 'Same industry',
  return_correlation: 'How closely the two stocks move',
  correlation_partner: 'Among the stocks that move most alike',
  product_peer: 'Similar products',
  product_similarity: 'How similar their products are',
};
const CATEGORIES: Record<string, string> = {
  role: 'Its role',
  flow: 'What flows between them',
  time_of_day: 'Time of the release',
  release_kind: 'Kind of release',
  event: 'Kind of event',
};

/** A model feature in words, as a forecast's drivers name it. */
export function driverName(feature: string): string {
  if (feature in FEATURES) return FEATURES[feature];
  const firm = /^(source|target)_(.+)$/.exec(feature);
  if (firm) {
    const owner = firm[1] === 'source' ? 'The source’s' : 'Its';
    if (firm[2].startsWith('sector_')) return `${owner} sector`;
    if (firm[2] in FIRM_FEATURES) return `${owner} ${FIRM_FEATURES[firm[2]]}`;
  }
  const content = /^(net|count|tone|guidance_change)_(.+)$/.exec(feature);
  if (content) {
    if (content[1] === 'guidance_change') return `Guidance change: ${plain(content[2])}`;
    const channel = Object.keys(CHANNEL_NAMES)
      .sort((a, b) => b.length - a.length)
      .find((name) => content[2].startsWith(name)) as ShockStatement['channel'] | undefined;
    if (channel) {
      const name = CHANNEL_NAMES[channel];
      if (content[1] === 'tone') return `Tone on ${name.toLowerCase()}`;
      const wide = content[2].includes('market_wide') ? ' across the market' : '';
      return `${name} statements${wide}`;
    }
  }
  const category = Object.keys(CATEGORIES).find((name) => feature.startsWith(`${name}_`));
  return category ? CATEGORIES[category] : plain(feature);
}

function plain(name: string): string {
  const words = name.replaceAll('_', ' ');
  return words.charAt(0).toUpperCase() + words.slice(1);
}

/** Drivers with the same words, such as two columns of demand statements, as one. */
export function namedDrivers(drivers: Driver[]): { name: string; impact: number }[] {
  const sums = new Map<string, number>();
  for (const driver of drivers) {
    const name = driverName(driver.feature);
    sums.set(name, (sums.get(name) ?? 0) + driver.impact);
  }
  return [...sums]
    .map(([name, impact]) => ({ name, impact }))
    .sort((a, b) => Math.abs(b.impact) - Math.abs(a.impact));
}

const TIMES: Record<NonNullable<UpcomingEvent['time_of_day']>, string> = {
  before_open: 'before the open',
  during_session: 'during the day',
  after_close: 'after the close',
};

/** What is known of a coming release beside its date: when in the day, whether it is estimated. */
export function releaseTiming(event: UpcomingEvent): string {
  if (event.estimated) return 'date estimated from past releases';
  return event.time_of_day ? TIMES[event.time_of_day] : 'date confirmed';
}

/** What analysts expect of a release: "EPS $1.10, revenue $4B"; null without an estimate. */
export function consensusText(consensus: UpcomingEvent['consensus']): string | null {
  if (!consensus) return null;
  const parts = [
    consensus.eps === null ? null : `EPS ${price.format(consensus.eps)}`,
    consensus.revenue === null ? null : `revenue ${formatCompactMoney(consensus.revenue)}`,
  ].filter((part) => part !== null);
  return parts.length ? parts.join(', ') : null;
}

const MAGNITUDE_WEIGHTS: Record<ShockStatement['magnitude'], number> = {
  minor: 1,
  moderate: 2,
  major: 3,
};
// What a Channel's quantity moving up and down is called in a sentence about the company.
const MOVES: Partial<Record<ShockStatement['channel'], [string, string]>> = {
  demand: ['demand is rising', 'demand is falling'],
  supply: ['supply is improving', 'supply is tightening'],
  input_cost: ['its costs are rising', 'its costs are falling'],
  pricing: ['its prices are rising', 'its prices are falling'],
  inventory: ['its inventory is building', 'its inventory is shrinking'],
  investment: ['it is investing more', 'it is investing less'],
  financial_condition: ['its finances are stronger', 'its finances are weaker'],
  regulation: ['regulation weighs more on it', 'regulation weighs less on it'],
};
const CONTROL: Record<ShockStatement['control_subtype'], string> = {
  acquired: 'it is being acquired',
  acquirer: 'it is acquiring a company',
  divestiture: 'it is selling part of itself',
  spin_off: 'it is spinning off part of itself',
  not_applicable: 'its ownership is changing',
};

/** What a disclosure says, in one sentence built from its typed statements alone: the two Channels
 * that weigh most, each by the way its quantity moves on balance. Null when none has a way. */
export function cardSentence(name: string, statements: ShockStatement[]): string | null {
  const weights = new Map<string, { said: string; weight: number }>();
  const add = (key: string, said: string, by: number) =>
    weights.set(key, { said, weight: (weights.get(key)?.weight ?? 0) + by });
  for (const statement of statements) {
    const weight = MAGNITUDE_WEIGHTS[statement.magnitude];
    const moves = MOVES[statement.channel];
    if (moves) {
      const way = { up: 1, down: -1, not_applicable: 0 }[statement.quantity_direction];
      add(statement.channel, '', way * weight);
    } else if (statement.channel === 'corporate_control') {
      add('corporate_control', CONTROL[statement.control_subtype], weight);
    } else if (statement.channel === 'reporting_integrity') {
      add('reporting_integrity', 'its past reporting has a problem', weight);
    }
  }
  const said = [...weights]
    .filter(([, { weight }]) => weight !== 0)
    .sort(([, a], [, b]) => Math.abs(b.weight) - Math.abs(a.weight))
    .slice(0, 2)
    .map(([channel, { said: words, weight }]) => {
      const moves = MOVES[channel as ShockStatement['channel']];
      return moves ? moves[weight > 0 ? 0 : 1] : words;
    });
  return said.length ? `${name} says ${said.join(' and ')}.` : null;
}

const KIND_SENTENCES: Record<string, string> = {
  bankruptcy: 'filed for bankruptcy',
  cybersecurity_incident: 'reported a cybersecurity incident',
  exit_costs: 'is closing or cutting operations',
  impairment: 'wrote down assets',
  non_reliance: 'said its past financial statements cannot be relied on',
  officer_change: 'is changing its CEO or CFO',
};

/** What an Event is, in one sentence, before anything of its content has been read. */
export function eventSentence(
  name: string,
  event: Pick<Event, 'event_class' | 'material_kinds'>
): string {
  const kinds = event.material_kinds.map((kind) => KIND_SENTENCES[kind] ?? 'reported an event');
  const parts = event.event_class === 'earnings' ? ['released results', ...kinds] : kinds;
  return `${name} ${parts.length ? parts.join(' and ') : 'filed a material event'}.`;
}

/** What an Event is in a word or two, for a list: "Results", "Bankruptcy", "Results, Impairment". */
export function eventLabel(event: Pick<Event, 'event_class' | 'material_kinds'>): string {
  const kinds = event.material_kinds.map((kind) => MATERIAL_KIND_NAMES[kind] ?? kind);
  const parts = event.event_class === 'earnings' ? ['Results', ...kinds] : kinds;
  return parts.length ? parts.join(', ') : 'Material event';
}
