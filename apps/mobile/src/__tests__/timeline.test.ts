import type { Event } from '@disprop/shared';

import { timeline } from '@/events/timeline';

const company = { cik: 789019, symbol: 'MSFT', name: 'MICROSOFT CORP' };
const disclosure = (accession: string, accepted_at: string, form = '8-K') => ({
  accession,
  form,
  accepted_at,
  items: form === '8-K' ? ['1.05'] : [],
  url: `https://www.sec.gov/${accession}`,
});

const event = (overrides: Partial<Event>): Event => ({
  event_id: 'a',
  company,
  event_class: 'material',
  material_kinds: ['cybersecurity_incident'],
  event_date: '2024-01-17',
  day0: '2024-01-17',
  window_end: '2024-01-22',
  first_accepted_at: '2024-01-19T21:39:00Z',
  disclosures: [disclosure('a', '2024-01-19T21:39:00Z')],
  ...overrides,
});

test('Day 0 comes before a filing the market could react ahead of', () => {
  expect(timeline(event({})).map((step) => step.label)).toEqual([
    'Event date',
    'Day 0',
    '8-K filed: Item 1.05',
    'Announcement window ends',
  ]);
});

test('a filing accepted during a session comes before that session as Day 0', () => {
  const release = event({
    event_class: 'earnings',
    material_kinds: [],
    event_date: '2022-07-28',
    day0: '2022-07-28',
    window_end: '2022-07-28',
    disclosures: [disclosure('a', '2022-07-28T11:00:00Z'), disclosure('b', '2022-07-28T14:00:00Z')],
  });

  expect(timeline(release).map((step) => step.key)).toEqual(['event-date', 'a', 'b', 'day0']);
});

test('a 6-K, which has no items, is named by its form', () => {
  const release = event({ disclosures: [disclosure('a', '2024-01-19T21:39:00Z', '6-K')] });

  expect(timeline(release).map((step) => step.label)).toContain('6-K filed');
});
