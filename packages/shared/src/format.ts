// Formatting and the product-language display rules (ADR-0018, ADR-0020): outputs are Expected
// impacts, ranges, upside, downside and exposure, never advice to buy or sell or a price target.
import type { components } from './schema.ts';

export type Company = components['schemas']['Company'];
export type Range = components['schemas']['Range'];
export type Event = components['schemas']['Event'];
export type Relation = components['schemas']['CalendarEntry']['relation'];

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
  moves_with: 'Moves with',
};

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
