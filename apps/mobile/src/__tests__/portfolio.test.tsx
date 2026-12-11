import { render, screen } from '@testing-library/react-native';

import PortfolioScreen from '@/app/index';

jest.mock('expo-router', () => ({ Stack: { Screen: () => null } }));

test('the Portfolio screen renders', async () => {
  await render(<PortfolioScreen />);
  expect(screen.getByText(/Baseline ranges/)).toBeOnTheScreen();
});
