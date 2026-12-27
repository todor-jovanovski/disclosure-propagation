import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react-native';

import PortfolioScreen from '@/app/(tabs)/portfolio/index';

jest.mock('expo-router', () => ({
  Link: ({ children }: { children: React.ReactNode }) => children,
  Stack: { Screen: () => null },
  router: { push: jest.fn() },
}));

jest.mock('@/ambient/use-inbox', () => ({ useInbox: () => ({ items: [], refresh: () => {} }) }));

jest.mock('@/settings/settings', () => ({
  useSettings: () => ({ connection: { baseUrl: 'http://api.test', token: 't' }, asOf: null }),
}));

const mockRange = (horizon: number, coverage: number, half: number) => ({
  kind: 'baseline',
  horizon_days: horizon,
  coverage,
  lower: -half,
  upper: half,
  expected: null,
});

const mockPortfolio = {
  as_of: '2026-12-12T00:00:00Z',
  session: '2026-12-07',
  value: 10_000,
  ranges: [mockRange(1, 0.8, 0.03), mockRange(5, 0.8, 0.06)],
  range_note: null,
  entries: [
    {
      company: { cik: 320193, symbol: 'AAPL', name: 'Apple Inc.' },
      relation: 'holding',
      shares: 10,
      price: { session: '2026-12-07', close: 1000 },
      value: 10_000,
      weight: 1,
      ranges: [mockRange(1, 0.8, 0.0163)],
      range_note: null,
      next_event: {
        company: { cik: 320193, symbol: 'AAPL', name: 'Apple Inc.' },
        release_date: '2027-01-28',
        estimated: true,
      },
    },
  ],
};

jest.mock('@/api/hooks', () => ({
  usePortfolio: () => ({ data: mockPortfolio, isError: false, isRefetching: false }),
  useEvents: () => ({ data: [], isError: false, isRefetching: false }),
  usePortfolioHistory: () => ({
    data: {
      values: [
        { session: '2026-11-30', value: 8_000 },
        { session: '2026-12-07', value: 10_000 },
      ],
      note: null,
    },
    error: null,
  }),
}));

test('the portfolio shows its value, its ranges and each holding with its next Event', async () => {
  await render(
    <QueryClientProvider client={new QueryClient()}>
      <PortfolioScreen />
    </QueryClientProvider>
  );

  expect(screen.getByText('$10,000')).toBeOnTheScreen();
  expect(screen.getByText('+25.0% since Nov 30')).toBeOnTheScreen();
  expect(screen.getByText('±3.0%')).toBeOnTheScreen();
  expect(screen.getByText('±$300')).toBeOnTheScreen();
  expect(
    screen.getByText(
      'Four days in five, your portfolio moves less than $300 either way by the next close.'
    )
  ).toBeOnTheScreen();
  expect(screen.getByText('Apple')).toBeOnTheScreen();
  expect(screen.getByText('±1.6%')).toBeOnTheScreen();
  expect(screen.getByText('100% of the portfolio, reports about Jan 28')).toBeOnTheScreen();
  expect(screen.queryByText(/Replaying/)).toBeNull();
});
