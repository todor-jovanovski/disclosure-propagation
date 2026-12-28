import { useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';

import { inbox, type InboxItem } from '@/ambient/inbox';
import { onDecisionsChange, store } from '@/ambient/store';
import { useSettings } from '@/settings/settings';

/** The delivered updates of live use, or of replays while one is on, read again when one is
 * decided or opened, and whenever the screen comes into view, since a Digest's time may have
 * passed. */
export function useInbox(): { items: InboxItem[]; refresh: () => void } {
  const replay = useSettings().replay !== null;
  const [items, setItems] = useState<InboxItem[]>(() => inbox(store, new Date(), replay));
  const refresh = useCallback(() => setItems(inbox(store, new Date(), replay)), [replay]);
  useFocusEffect(refresh);
  useEffect(() => onDecisionsChange(refresh), [refresh]);
  return { items, refresh };
}
