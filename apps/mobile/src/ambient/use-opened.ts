import { useEffect } from 'react';

import type { Source } from '@/ambient/decisions';
import { respond } from '@/ambient/learn';
import { store } from '@/ambient/store';

const SOURCES: readonly Source[] = ['notification', 'digest', 'widget', 'app'];

/** Records that the user opened an Event, from where the screen was opened, which engages them
 * with every update delivered about it. */
export function useOpened(eventId: string, source: string | undefined) {
  useEffect(() => {
    const from = SOURCES.find((known) => known === source) ?? 'app';
    respond(store, eventId, 'opened', from, new Date());
  }, [eventId, source]);
}
