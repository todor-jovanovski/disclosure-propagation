import { useQueryClient } from '@tanstack/react-query';
import * as Notifications from 'expo-notifications';
import { router } from 'expo-router';
import { useEffect } from 'react';
import { AppState } from 'react-native';

import { useSettings } from '@/settings/settings';
import { checkInBackground } from '@/updates/background';
import { allowNotifications, tappedEventId } from '@/updates/notifications';
import { runUpdateCheck } from '@/updates/run';

/** Checks for updates whenever the app comes to the foreground or its moment changes, refreshing
 * what it shows when there are any, and opens the Event of a tapped notification. */
export function useUpdates() {
  const { connection, asOf } = useSettings();
  const queries = useQueryClient();
  const response = Notifications.useLastNotificationResponse();

  useEffect(() => {
    if (connection === null) return;
    const check = () =>
      void runUpdateCheck()
        .then((notified) => {
          if (notified.length) void queries.invalidateQueries();
        })
        .catch(() => undefined);
    void allowNotifications().then((allowed) => {
      if (allowed) void checkInBackground();
      check();
    });
    const subscription = AppState.addEventListener('change', (state) => {
      if (state === 'active') check();
    });
    return () => subscription.remove();
  }, [connection, asOf, queries]);

  useEffect(() => {
    const eventId = response ? tappedEventId(response) : null;
    if (eventId === null) return;
    router.push(`/event/${eventId}`);
    Notifications.clearLastNotificationResponse();
  }, [response]);
}
