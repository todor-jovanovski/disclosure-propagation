import { SCHEMA_HASH } from '@disprop/shared';
import { createAsyncStoragePersister } from '@tanstack/query-async-storage-persister';
import { focusManager, QueryClient } from '@tanstack/react-query';
import Storage from 'expo-sqlite/kv-store';
import { AppState } from 'react-native';

const WEEK = 7 * 24 * 60 * 60 * 1000;

// Returning to the app asks again for what its screens show, as returning to a browser's tab does.
focusManager.setEventListener((setFocused) => {
  const subscription = AppState.addEventListener('change', (state) =>
    setFocused(state === 'active')
  );
  return () => subscription.remove();
});

// Answers stay cached for a week, so the app opens on the last state it saw when offline.
export const queryClient = new QueryClient({
  defaultOptions: {
    queries: { staleTime: 60 * 1000, gcTime: WEEK, retry: 1 },
  },
});

export const persistOptions = {
  persister: createAsyncStoragePersister({ storage: Storage, key: 'query-cache' }),
  maxAge: WEEK,
  // An answer saved under another schema can lack fields the screens read, so it is discarded.
  buster: SCHEMA_HASH,
};
