import { formatDate, formatMoment, type Event } from '@disprop/shared';
import { Linking } from 'react-native';

import type { Step } from '@/components/timeline';

// A session's close, late enough in UTC for either side of daylight saving time: what orders
// a session after a filing accepted during it.
const CLOSE = 'T21:00:00Z';

/** The Event's dates and filings in time order: the date it reports, each filing as it was
 * accepted, Day 0 and the end of its Announcement window. Day 0 comes before a filing when the
 * market could react before it, as to an incident made public before its 8-K. */
export function timeline(event: Event): Step[] {
  const steps: (Step & { at: string })[] = [
    {
      key: 'event-date',
      at: `${event.event_date}T00:00:00Z`,
      when: formatDate(event.event_date),
      label: 'Event date',
      detail: 'The date the filing gives for what it reports',
      tone: 'textTertiary',
    },
    ...event.disclosures.map((disclosure) => ({
      key: disclosure.accession,
      at: disclosure.accepted_at,
      when: formatMoment(disclosure.accepted_at),
      label: disclosure.items.length
        ? `${disclosure.form} filed: Item${disclosure.items.length > 1 ? 's' : ''} ${disclosure.items.join(', ')}`
        : `${disclosure.form} filed`,
      detail: `Accession ${disclosure.accession}`,
      tone: 'accent' as const,
      onPress: () => void Linking.openURL(disclosure.url),
    })),
    {
      key: 'day0',
      at: `${event.day0}${CLOSE}`,
      when: formatDate(event.day0),
      label: 'Day 0',
      detail: 'The first session that could react',
      tone: event.event_class,
    },
  ];
  if (event.window_end !== event.day0) {
    steps.push({
      key: 'window-end',
      at: `${event.window_end}${CLOSE}`,
      when: formatDate(event.window_end),
      label: 'Announcement window ends',
      tone: event.event_class,
    });
  }
  return steps.sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
}
