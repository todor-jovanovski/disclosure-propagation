import { fireEvent, render, screen } from '@testing-library/react-native';

import RecordScreen from '@/app/(tabs)/record/index';

jest.mock('@/settings/settings', () => ({
  useSettings: () => ({ connection: { baseUrl: 'http://api.test', token: 't' }, asOf: null }),
}));

const group = (
  outcome: string,
  name: string,
  nominal: number,
  ranges: number,
  coverage: number | null
) => ({ kind: 'impact', outcome, horizon_days: 1, nominal, group: name, ranges, coverage });
let mockRecord = {
  as_of: '2027-06-01T12:00:00Z',
  kind: 'impact',
  groups: [
    group('drift_5', 'All forecasts', 0.8, 300, 0.75),
    group('drift_5', 'Suppliers', 0.8, 12, null),
    group('transfer', 'All forecasts', 0.8, 5_000, 0.806),
    group('transfer', 'All forecasts', 0.95, 5_000, 0.948),
    group('transfer', 'Suppliers', 0.8, 2_000, 0.791),
    group('transfer', 'Suppliers', 0.95, 2_000, 0.951),
  ],
  history: [],
  logged: 420,
  resolved: 380,
  note: null,
};

jest.mock('@/api/hooks', () => ({
  useTrackRecord: () => ({ data: mockRecord, isError: false, isRefetching: false }),
}));

test('the track record leads with the kind most ranges ended for, and splits it', async () => {
  await render(<RecordScreen />);

  expect(
    screen.getByText('The past year’s ranges held 80.6% of the time, as often as they promise.')
  ).toBeOnTheScreen();
  expect(screen.getByText('80.6% of 5,000 held, 80% promised')).toBeOnTheScreen();
  expect(screen.getByText('Suppliers')).toBeOnTheScreen();
  expect(screen.getByText('79.1%')).toBeOnTheScreen();
  await fireEvent.press(screen.getByLabelText('95% ranges'));
  expect(screen.getByText('95.1%')).toBeOnTheScreen();
  await fireEvent.press(screen.getByLabelText('80% ranges'));
  await fireEvent.press(screen.getByText('5 days after'));
  expect(screen.getByText('Too few')).toBeOnTheScreen();
  expect(screen.getByText('420')).toBeOnTheScreen();
});

test('a replay to a time without forecasts leaves the kind chosen before', async () => {
  const view = await render(<RecordScreen />);
  await fireEvent.press(screen.getByText('5 days after'));
  const baseline = { kind: 'baseline', outcome: 'return', nominal: 0.8 };
  mockRecord = {
    ...mockRecord,
    kind: 'baseline',
    groups: [
      { ...baseline, horizon_days: 1, group: 'All companies', ranges: 9_000, coverage: 0.797 },
      { ...baseline, horizon_days: 1, group: 'Larger companies', ranges: 3_000, coverage: 0.801 },
    ],
  };
  await view.rerender(<RecordScreen />);

  expect(screen.getByText('Larger companies')).toBeOnTheScreen();
  expect(screen.getByText('80.1%')).toBeOnTheScreen();
});
