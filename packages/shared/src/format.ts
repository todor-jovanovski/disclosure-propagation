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

/** "Earnings Event", or "Material Event: Bankruptcy" with its kinds. */
export function eventName(event: Pick<Event, 'event_class' | 'material_kinds'>): string {
  const kinds = event.material_kinds.map((kind) => MATERIAL_KIND_NAMES[kind] ?? kind);
  if (event.event_class === 'earnings') {
    return kinds.length ? `Earnings Event with ${kinds.join(', ')}` : 'Earnings Event';
  }
  return kinds.length ? `Material Event: ${kinds.join(', ')}` : 'Material Event';
}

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

/** How strongly a Link ties its firms, from 0 to 1, by the Dependency its filings state. */
export function linkWeight(link: Link): number {
  if (link.role === 'customer') {
    if (link.revenue_share !== null) return Math.min(1, 0.4 + link.revenue_share * 2);
    return {
      largest_customer: 0.8,
      significant_customer: 0.6,
      mentioned: 0.3,
      not_applicable: 0.3,
    }[link.supplier_dependency];
  }
  if (link.role === 'supplier') {
    return {
      sole_source: 1,
      limited_sources: 0.75,
      one_of_several: 0.45,
      mentioned: 0.3,
      not_applicable: 0.3,
    }[link.customer_dependency];
  }
  return link.prominence === 'principal' ? 0.6 : 0.3;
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

/** Guidance as a range of figures, a single figure, or its withdrawal. */
export function formatGuidance(guidance: Guidance): string {
  if (guidance.status === 'withdrawn') return 'Withdrawn';
  const show = (text: string) =>
    guidance.percent ? `${text}%` : formatFigure(text, guidance.scale, guidance.currency);
  const { low_text: low, high_text: high } = guidance;
  if (low && high && low !== high) return `${show(low)} to ${show(high)}`;
  return show(low ?? high ?? '');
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

// SEC's records end some names with the state of incorporation, which tells apart filers of the
// same name: "DIODES INC /DEL/", "NVIDIA CORP/CA".
const STATE_SUFFIX = /\s*\/[A-Z]{2,3}\/?$/;

/** A company's name without the state SEC's records add to some, or what else is known of it. */
export function displayName(company: Company): string {
  return company.name?.replace(STATE_SUFFIX, '') || company.symbol || `CIK ${company.cik}`;
}

/** A company's ticker, or what else is known of it. */
export function companySymbol(company: Company): string {
  return company.symbol ?? `CIK ${company.cik}`;
}
