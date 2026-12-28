import { act, render } from '@testing-library/react-native';

import { queryClient } from '@/api/query-client';
import { SettingsProvider, useSettings } from '@/settings/settings';

const mockSaved = new Map<string, string>();
jest.mock('expo-sqlite/kv-store', () => ({
  __esModule: true,
  default: {
    getItemSync: (key: string) => mockSaved.get(key) ?? null,
    setItemSync: (key: string, value: string) => mockSaved.set(key, value),
    removeItemSync: (key: string) => mockSaved.delete(key),
  },
}));
jest.mock('expo-secure-store', () => ({
  getItem: (key: string) => mockSaved.get(key) ?? null,
  setItem: (key: string, value: string) => mockSaved.set(key, value),
}));

test('pairing with another server forgets what the last one answered', async () => {
  let settings: ReturnType<typeof useSettings> | undefined;
  function Reader() {
    settings = useSettings();
    return null;
  }
  await render(
    <SettingsProvider>
      <Reader />
    </SettingsProvider>
  );
  await act(() => settings!.setConnection({ baseUrl: 'http://one.test/', token: 'a' }));
  queryClient.setQueryData(['portfolio', 'live'], { value: 1 });

  // A new token for the same server keeps its answers.
  await act(() => settings!.setConnection({ baseUrl: 'http://one.test', token: 'b' }));
  expect(queryClient.getQueryData(['portfolio', 'live'])).toEqual({ value: 1 });

  await act(() => settings!.setConnection({ baseUrl: 'http://two.test', token: 'b' }));
  expect(queryClient.getQueryData(['portfolio', 'live'])).toBeUndefined();
});
