import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';

import { inbox, type InboxItem } from '@/ambient/inbox';
import { store } from '@/ambient/store';

/** The delivered updates, read again whenever the screen comes into view. */
export function useInbox(): { items: InboxItem[]; refresh: () => void } {
  const [items, setItems] = useState<InboxItem[]>(() => inbox(store, new Date()));
  const refresh = useCallback(() => setItems(inbox(store, new Date())), []);
  useFocusEffect(refresh);
  return { items, refresh };
}
