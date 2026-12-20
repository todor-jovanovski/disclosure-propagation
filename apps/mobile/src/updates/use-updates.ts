import { useQueryClient } from '@tanstack/react-query';
import * as Notifications from 'expo-notifications';
import { router } from 'expo-router';
import { useEffect } from 'react';
import { AppState } from 'react-native';

import { respond } from '@/ambient/learn';
import { readPreferences } from '@/ambient/preferences';
import { recordUse } from '@/ambient/sensing/device';
import { startLearningPlaces, stopLearningPlaces } from '@/ambient/sensing/location';
import { store } from '@/ambient/store';
import { useSettings } from '@/settings/settings';
import { checkInBackground } from '@/updates/background';
import { allowNotifications, readResponse } from '@/updates/notifications';
import { runUpdateCheck } from '@/updates/run';

// While a replay's clock runs, the app checks as often as the moment moves.
const RUNNING_CHECK_MS = 60_000;

/** Checks for updates whenever the app comes to the foreground or its moment changes, and every
 * minute while a replay's clock runs, refreshing what it shows when there are any; records the
 * user's responses to notifications and opens what a tapped one names. */
export function useUpdates() {
  const { connection, asOf, replay } = useSettings();
  const queries = useQueryClient();
  const response = Notifications.useLastNotificationResponse();
  const running = replay?.runningSince != null;

  useEffect(() => {
    recordUse(new Date());
    // Sampling follows the preference, also when the permission was taken back outside the app.
    const sampling = readPreferences().sensors.location
      ? startLearningPlaces()
      : stopLearningPlaces();
    void sampling.catch(() => undefined);
  }, []);

  useEffect(() => {
    if (connection === null) return;
    const check = () =>
      void runUpdateCheck()
        .then((decisions) => {
          if (decisions.length) void queries.invalidateQueries();
        })
        .catch(() => undefined);
    void allowNotifications().then((allowed) => {
      if (allowed) void checkInBackground();
      check();
    });
    const subscription = AppState.addEventListener('change', (state) => {
      if (state !== 'active') return;
      recordUse(new Date());
      check();
    });
    const ticking = running ? setInterval(check, RUNNING_CHECK_MS) : null;
    return () => {
      subscription.remove();
      if (ticking) clearInterval(ticking);
    };
    // A running replay's asOf changes every minute; its own timer checks then.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connection, running ? replay?.runningSince : asOf, queries]);

  useEffect(() => {
    if (!response) return;
    const { eventId, digest, kind } = readResponse(response);
    if (digest) router.push('/updates');
    // The Event screen records the opening itself, with where it was opened from.
    else if (eventId !== null && kind === 'opened') {
      router.push({ pathname: '/event/[id]', params: { id: eventId, source: 'notification' } });
    } else if (eventId !== null && kind !== null) {
      respond(store, eventId, kind, 'notification', new Date());
    }
    Notifications.clearLastNotificationResponse();
  }, [response]);
}
