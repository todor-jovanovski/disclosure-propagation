import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { fireEvent, render, screen } from '@testing-library/react-native';

import CompanyScreen from '@/app/company/[cik]';

jest.mock('expo-router', () => ({
  Stack: { Screen: () => null },
  router: { push: jest.fn() },
  useLocalSearchParams: () => ({ cik: '1' }),
}));

jest.mock('@/settings/settings', () => ({
  useSettings: () => ({ connection: { baseUrl: 'http://api.test', token: 't' }, asOf: null }),
}));

const alpha = { cik: 1, symbol: 'ALP', name: 'Alpha Corp' };
const beta = { cik: 2, symbol: 'BET', name: 'Beta Inc' };
const link = {
  role: 'supplier',
  company: beta,
  name: 'Beta Inc',
  since: '2021-02-19T21:00:00Z',
  flow: 'goods',
  revenue_share: null,
  supplier_dependency: 'significant_customer',
  customer_dependency: 'limited_sources',
  specificity: 'unknown',
  prominence: 'not_applicable',
  weight: 0.75,
  evidence: [
    {
      discloser: alpha,
      accession: '0000000001-22-k',
      accepted_at: '2022-02-18T21:00:00Z',
      url: 'https://www.sec.gov/a',
      quotes: ['Beta is our supplier.'],
    },
    {
      discloser: beta,
      accession: '0000000002-22-k',
      accepted_at: '2022-03-01T21:00:00Z',
      url: 'https://www.sec.gov/b',
      quotes: ['Alpha is our customer.'],
    },
  ],
};
const mockDetail = {
  as_of: '2022-05-23T12:00:00Z',
  company: alpha,
  industry: 'Semiconductors',
  price: null,
  ranges: [],
  range_note: 'no price at the latest session',
  track_record: [],
  next_event: null,
  recent_events: [],
  network: {
    reports_read: true,
    links: [
      link,
      {
        ...link,
        company: null,
        name: 'Acme Supplies Inc.',
        customer_dependency: 'mentioned',
        evidence: [link.evidence[0]],
      },
    ],
    unnamed_dependencies: [
      {
        role: 'customer',
        label: 'Customer A',
        share: 0.12,
        share_of: 'revenue',
        quote: 'Customer A accounted for 12% of our revenue.',
        accession: '0000000001-22-k',
        accepted_at: '2022-02-18T21:00:00Z',
        url: 'https://www.sec.gov/a',
      },
    ],
    linked_events: [],
  },
  moves_with: [],
  headlines: [
    {
      published_at: '2026-05-04T13:01:00Z',
      headline: 'Alpha Corp Opens a Plant in Ohio',
      summary: null,
      url: 'https://example.com/alpha',
      source: 'fiscal.ai',
    },
  ],
};

jest.mock('@/api/hooks', () => ({
  useCompany: () => ({ data: mockDetail, isError: false, isRefetching: false }),
  usePriceHistory: () => ({ data: undefined, error: null }),
}));

test('a company lists its Links by role, each opening the filings that state it', async () => {
  await render(
    <QueryClientProvider client={new QueryClient()}>
      <CompanyScreen />
    </QueryClientProvider>
  );

  expect(screen.getByText('Suppliers (2)')).toBeOnTheScreen();
  expect(screen.getByText('Beta, one of a few sources of goods')).toBeOnTheScreen();
  expect(screen.getByText('Both disclose it')).toBeOnTheScreen();
  expect(screen.getByText('Acme Supplies Inc.')).toBeOnTheScreen();
  expect(screen.getByText('Not listed')).toBeOnTheScreen();
  expect(screen.queryByText('“Beta is our supplier.”')).toBeNull();

  await fireEvent.press(screen.getByLabelText('BET, Supplier, show the filings that state it'));

  expect(screen.getByText('“Beta is our supplier.”')).toBeOnTheScreen();
  expect(screen.getByText('BET’s annual report, Tue, Mar 1, 2022')).toBeOnTheScreen();
  expect(screen.getByText('Customer A, 12% of revenue')).toBeOnTheScreen();
  expect(screen.getByText('Alpha Corp Opens a Plant in Ohio')).toBeOnTheScreen();
  expect(screen.getByText(/shown for context only/)).toBeOnTheScreen();
});
