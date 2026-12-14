import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react-native';

import { useOpened } from '@/ambient/use-opened';
import EventScreen from '@/app/event/[id]';

jest.mock('expo-router', () => ({
  Stack: { Screen: () => null },
  router: { push: jest.fn() },
  useLocalSearchParams: () => ({ id: '0000000001-06' }),
}));

jest.mock('@/ambient/use-opened', () => ({ useOpened: jest.fn() }));

jest.mock('@/settings/settings', () => ({
  useSettings: () => ({ connection: { baseUrl: 'http://api.test', token: 't' }, asOf: null }),
}));

const alpha = { cik: 1, symbol: 'ALP', name: 'Alpha Corp' };
const beta = { cik: 2, symbol: 'BET', name: 'Beta Inc' };
const statement = {
  accession: '0000000001-06',
  channel: 'demand',
  subject: 'Widget demand',
  quantity_direction: 'up',
  tone: 'positive',
  scope: 'firm_specific',
  timing: 'realized',
  magnitude: 'major',
  stated_change: null,
  control_subtype: 'not_applicable',
  novelty: 'changed',
  quote: 'Alpha Corp saw record Widget demand from Beta.',
  masked: false,
  counterparties: [{ name: 'Beta', role: 'customer', company: beta }],
};
const mockDetail = {
  as_of: '2022-07-28T12:00:00Z',
  event: {
    event_id: '0000000001-06',
    company: alpha,
    event_class: 'earnings',
    material_kinds: [],
    event_date: '2022-07-27',
    day0: '2022-07-28',
    window_end: '2022-07-28',
    first_accepted_at: '2022-07-27T21:05:00Z',
    disclosures: [
      {
        accession: '0000000001-06',
        form: '8-K',
        accepted_at: '2022-07-27T21:05:00Z',
        items: ['2.02'],
        url: 'https://www.sec.gov/x',
      },
    ],
  },
  shock_card: {
    release_kind: 'scheduled_release',
    statements: [
      statement,
      {
        ...statement,
        channel: 'idiosyncratic',
        subject: 'plant closure',
        quantity_direction: 'not_applicable',
        tone: 'negative',
        novelty: null,
        quote: '[Company] will close its Ohio plant.',
        masked: true,
        counterparties: [],
      },
    ],
    figures: [
      {
        accession: '0000000001-06',
        item: 'eps_diluted_gaap',
        period: 'quarter',
        period_end: '2022-06-30',
        value_text: '1.25',
        value: 1.25,
        scale: 'units',
        currency: 'USD',
      },
    ],
    guidance: [],
  },
  targets: [
    {
      link: {
        role: 'supplier',
        company: beta,
        name: 'Beta Inc',
        since: '2021-02-19T21:00:00Z',
        flow: 'goods',
        revenue_share: null,
        supplier_dependency: 'significant_customer',
        customer_dependency: 'sole_source',
        specificity: 'unknown',
        prominence: 'not_applicable',
        weight: 1,
        evidence: [],
      },
      ranges: [{ kind: 'baseline', horizon_days: 1, coverage: 0.8, lower: -0.024, upper: 0.024 }],
      range_note: null,
    },
  ],
  moves_with: [],
};

jest.mock('@/api/hooks', () => ({
  useEvent: () => ({ data: mockDetail, isError: false, isRefetching: false }),
}));

test('an Event shows its Shock card quoted as filed and the companies it is linked to', async () => {
  await render(
    <QueryClientProvider client={new QueryClient()}>
      <EventScreen />
    </QueryClientProvider>
  );

  expect(screen.getByText('Scheduled release')).toBeOnTheScreen();
  expect(screen.getByText('“Alpha Corp saw record Widget demand from Beta.”')).toBeOnTheScreen();
  expect(screen.getByText('Demand ↑')).toBeOnTheScreen();
  expect(screen.getByText('Changed')).toBeOnTheScreen();
  expect(screen.getByText('BET · customer ›')).toBeOnTheScreen();
  expect(screen.getByText(/with the company’s names masked$/)).toBeOnTheScreen();
  expect(screen.getByText('Diluted EPS (GAAP)')).toBeOnTheScreen();
  expect(screen.getByText('$1.25')).toBeOnTheScreen();
  expect(screen.getByText('Beta Inc · Sole source of goods')).toBeOnTheScreen();
  expect(screen.getByText('±2.4%')).toBeOnTheScreen();
});

test('opening an Event records it as an engagement with its updates', async () => {
  await render(
    <QueryClientProvider client={new QueryClient()}>
      <EventScreen />
    </QueryClientProvider>
  );

  expect(useOpened).toHaveBeenCalledWith(mockDetail.event.event_id, undefined);
});
