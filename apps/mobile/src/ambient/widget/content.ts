import {
  companySymbol,
  findRange,
  formatDate,
  formatMoney,
  formatMoneyRange,
  formatShortDate,
  type components,
} from '@disprop/shared';

import type { Decision } from '@/ambient/decisions';

type Portfolio = components['schemas']['Portfolio'];

/** What the widget shows, formatted by the app: the widget's runtime has no formatting of its
 * own. The portfolio's state at a glance, and the updates waiting for the user. */
export type WidgetContent = {
  value: string;
  /** The portfolio's 1-day 80% Baseline range in money, or why there is none. */
  range: string;
  /** The next relevant Event, or nothing. */
  next: string;
  /** Updates delivered to the widget or the Digest that the user has not opened. */
  waiting: number;
  latest: string;
  /** The close the values are as of. */
  asOf: string;
};

export const EMPTY: WidgetContent = {
  value: 'Disprop',
  range: 'Open the app to connect',
  next: '',
  waiting: 0,
  latest: '',
  asOf: '',
};

/** The widget's content from the portfolio and the waiting updates, most urgent first. */
export function widgetContent(portfolio: Portfolio, waiting: Decision[]): WidgetContent {
  const day = findRange(portfolio.ranges, 1, 0.8);
  const next = portfolio.entries
    .map((entry) => entry.next_event)
    .filter((event) => event !== null)
    .sort((a, b) => a.release_date.localeCompare(b.release_date))[0];
  return {
    value: portfolio.value === null ? 'No holdings priced' : formatMoney(portfolio.value),
    range:
      day && portfolio.value !== null
        ? `${formatMoneyRange(day, portfolio.value)} in a day, 80% range`
        : (portfolio.range_note ?? ''),
    next: next
      ? `${companySymbol(next.company)} earnings ${formatShortDate(next.release_date)}${next.estimated ? ' (est.)' : ''}`
      : '',
    waiting: waiting.length,
    latest: waiting[0]?.title ?? '',
    asOf: portfolio.session ? `At the close of ${formatDate(portfolio.session)}` : '',
  };
}
