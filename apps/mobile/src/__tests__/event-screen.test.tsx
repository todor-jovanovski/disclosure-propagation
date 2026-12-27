import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react-native';

import { respond } from '@/ambient/learn';
import EventScreen from '@/app/event/[id]';

jest.mock('expo-router', () => ({
  Stack: { Screen: () => null },
  router: { push: jest.fn() },
  useLocalSearchParams: () => ({ id: '0000000001-06' }),
}));

jest.mock('@/ambient/learn', () => ({ respond: jest.fn() }));
jest.mock('@/ambient/store', () => ({ store: {} }));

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
const forecast = {
  moment: 'release',
  outcome: 'source_reaction',
  made_at: '2022-07-27T21:05:00Z',
  session: '2022-07-28',
  resolves_at: '2022-07-28T20:00:00Z',
  expected: 0.012,
  lower_80: -0.031,
  upper_80: 0.055,
  lower_95: -0.06,
  upper_95: 0.084,
  drivers: [
    {
      feature: 'net_demand_firm_specific_realized_major_novel',
      group: 'content',
      value: 1,
      impact: 0.011,
      width: 0,
    },
  ],
  realized: null as number | null,
  group_forecasts: 1518,
  group_coverage: 0.8024,
  model: 'lightgbm',
};
const mockDetail = {
  as_of: '2022-07-28T12:00:00Z',
  consensus: { eps: 1.1, revenue: 4.3e9, feed: 'finnhub' },
  forecasts: [forecast],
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
      forecasts: [
        { ...forecast, outcome: 'transfer', expected: 0.004, lower_80: -0.018, upper_80: 0.026 },
      ],
    },
  ],
  moves_with: [],
  headlines: [
    {
      published_at: '2026-05-05T13:31:00Z',
      headline: 'Alpha Corp Shares Rise After Its Results',
      summary: null,
      url: 'https://example.com/alpha',
      source: 'fiscal.ai',
    },
  ],
};

// The Event query's state, which a test can take through loading as a moving moment does.
let mockEvent: { data: typeof mockDetail | undefined; isError: boolean; isRefetching: boolean } = {
  data: mockDetail,
  isError: false,
  isRefetching: false,
};

// The user holds the company the Event's Source buys from.
const mockPortfolio = { entries: [{ company: beta, relation: 'holding', ranges: [] }] };

jest.mock('@/api/hooks', () => ({
  useEvent: () => mockEvent,
  usePortfolio: () => ({ data: mockPortfolio }),
}));

test('an Event shows its Shock card quoted as filed and the companies it is linked to', async () => {
  await render(
    <QueryClientProvider client={new QueryClient()}>
      <EventScreen />
    </QueryClientProvider>
  );

  expect(screen.getByText('Alpha says demand is rising.')).toBeOnTheScreen();
  expect(screen.getByText('Scheduled release')).toBeOnTheScreen();
  expect(screen.getByText('“Alpha Corp saw record Widget demand from Beta.”')).toBeOnTheScreen();
  expect(screen.getByText('Demand ↑')).toBeOnTheScreen();
  expect(screen.getByText('Changed')).toBeOnTheScreen();
  expect(screen.getByText(/with the company’s names hidden/)).toBeOnTheScreen();
  expect(screen.getByText('Analysts expected EPS $1.10, revenue $4.3B.')).toBeOnTheScreen();
  expect(screen.getByText('Diluted EPS (GAAP)')).toBeOnTheScreen();
  expect(screen.getByText('$1.25')).toBeOnTheScreen();
  expect(screen.getByText('Sole source of goods')).toBeOnTheScreen();
  // The forecasts for the Event stand where the Baseline range did.
  expect(screen.getByText('What it may do to you')).toBeOnTheScreen();
  expect(screen.getByText('Supplier of ALP')).toBeOnTheScreen();
  expect(screen.getAllByText('-1.8% to +2.6%')).toHaveLength(2);
  expect(screen.getAllByText('+0.4% expected')).toHaveLength(2);
  expect(screen.queryByText('±2.4%')).toBeNull();
  expect(
    screen.getByText('Four times in five, -3.1% to +5.5% against the market.')
  ).toBeOnTheScreen();
  await fireEvent.press(screen.getByText('What moves it'));
  expect(screen.getByText('Demand statements')).toBeOnTheScreen();
  expect(screen.getByText('Alpha Corp Shares Rise After Its Results')).toBeOnTheScreen();
});

test('a forecast whose outcome is known says how it came out', async () => {
  const known = { ...mockDetail, forecasts: [{ ...forecast, realized: 0.034 }] };
  mockEvent = { ...mockEvent, data: known };
  await render(
    <QueryClientProvider client={new QueryClient()}>
      <EventScreen />
    </QueryClientProvider>
  );
  mockEvent = { ...mockEvent, data: mockDetail };

  expect(
    screen.getByText('It came to +3.4%, inside the 80% range of -3.1% to +5.5%.')
  ).toBeOnTheScreen();
});

test('opening an Event records it once as an engagement with its updates', async () => {
  jest.mocked(respond).mockClear();
  const client = new QueryClient();
  const tree = () => (
    <QueryClientProvider client={client}>
      <EventScreen />
    </QueryClientProvider>
  );
  const view = await render(tree());
  // A running replay's moment moves every minute, and the Event loads again as of each moment.
  for (const data of [undefined, mockDetail, undefined, mockDetail]) {
    mockEvent = { ...mockEvent, data };
    await view.rerender(tree());
  }

  expect(respond).toHaveBeenCalledTimes(1);
  expect(respond).toHaveBeenCalledWith(
    {},
    mockDetail.event.event_id,
    'opened',
    'app',
    expect.any(Date)
  );
});
