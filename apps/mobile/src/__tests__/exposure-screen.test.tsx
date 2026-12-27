import { render, screen } from '@testing-library/react-native';

import ExposureScreen from '@/app/(tabs)/exposure/index';

jest.mock('expo-router', () => ({ router: { push: jest.fn() } }));
jest.mock('@/settings/settings', () => ({
  useSettings: () => ({ connection: { baseUrl: 'http://api.test', token: 't' }, asOf: null }),
}));

const apple = { cik: 1, symbol: 'AAPL', name: 'Apple Inc.' };
const source = (cik: number, symbol: string, name: string, reach: number) => ({
  company: { cik, symbol, name },
  reach,
  expected: null as number | null,
  next_event: null,
  paths: [{ holding: apple, role: 'supplier', weight: 0.8 }],
});
const quiet = {
  kind: 'reach',
  sources: [
    source(2, 'SWKS', 'Skyworks Solutions, Inc.', 0.4),
    source(3, 'QRVO', 'Qorvo, Inc.', 0.2),
  ],
  channels: [] as { channel: string; favorable: number; unfavorable: number }[],
  favorable: null as number | null,
  unfavorable: null as number | null,
  note: null as string | null,
};
let mockExposure: typeof quiet = quiet;

jest.mock('@/api/hooks', () => ({
  useExposure: () => ({ data: mockExposure, isError: false, isRefetching: false }),
  usePortfolio: () => ({ data: { value: 10_000 } }),
}));

test('exposure names the companies outside the portfolio that can move it most', async () => {
  await render(<ExposureScreen />);

  expect(
    screen.getByText(
      'Skyworks Solutions can move your portfolio more than any other company you do not hold.'
    )
  ).toBeOnTheScreen();
  expect(screen.getAllByText('Supplier of AAPL')).toHaveLength(2);
  expect(screen.getByText('40%')).toBeOnTheScreen();
  expect(screen.getAllByText('of your range')).toHaveLength(2);
});

test('with forecasts, exposure says what open releases elsewhere are expected to add', async () => {
  mockExposure = {
    ...quiet,
    kind: 'impact',
    sources: [{ ...source(2, 'SWKS', 'Skyworks Solutions, Inc.', 0.4), expected: -0.004 }],
    channels: [{ channel: 'demand', favorable: 0.001, unfavorable: -0.005 }],
    favorable: 0.001,
    unfavorable: -0.005,
  };
  await render(<ExposureScreen />);

  expect(screen.getByText(/are expected to take \$40 from your portfolio/)).toBeOnTheScreen();
  expect(screen.getByText('By what the disclosures say')).toBeOnTheScreen();
  expect(screen.getByText('-0.4%')).toBeOnTheScreen();
  expect(screen.getByText('-$40')).toBeOnTheScreen();
});
