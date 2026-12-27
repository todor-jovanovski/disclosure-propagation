import { createApiClient } from '@disprop/shared';
import { useQueryClient } from '@tanstack/react-query';
import * as Notifications from 'expo-notifications';
import { router } from 'expo-router';
import { useEffect } from 'react';
import { AppState } from 'react-native';

import { readPreferences } from '@/ambient/preferences';
import { recordUse } from '@/ambient/sensing/device';
import { startLearningPlaces, stopLearningPlaces } from '@/ambient/sensing/location';
import { onDecisionsChange } from '@/ambient/store';
import { readAsOf, useSettings } from '@/settings/settings';
import { checkInBackground } from '@/updates/background';
import { allowNotifications, readResponse } from '@/updates/notifications';
import { recordAnswer, registerForPushes } from '@/updates/push';
import { refreshWidget, runUpdateCheck } from '@/updates/run';
import type { Trigger } from '@/ambient/decisions';

// While a replay's clock runs, the app checks as often as the moment moves.
const RUNNING_CHECK_MS = 60_000;

/** Checks for updates whenever the app comes to the foreground or its moment changes, and every
 * minute while a replay's clock runs, refreshing what it shows when there are any; registers for
 * the live pipeline's pushes, which wake it to check in the background; records the user's
 * responses to notifications and opens what a tapped one names. */
export function useUpdates() {
  const { connection, asOf, replay } = useSettings();
  const queries = useQueryClient();
  const response = Notifications.useLastNotificationResponse();
  const running = replay?.runningSince != null;

  useEffect(() => {
    if (openedByUser()) recordUse(new Date());
    // Sampling follows the preference, also when the permission was taken back outside the app.
    const sampling = readPreferences().sensors.location
      ? startLearningPlaces()
      : stopLearningPlaces();
    void sampling.catch(() => undefined);
  }, []);

  useEffect(() => {
    if (connection === null) return;
    const check = (trigger: Trigger) =>
      void runUpdateCheck(trigger)
        .then((decisions) => {
          if (decisions.length) void queries.invalidateQueries();
        })
        .catch(() => undefined);
    if (openedByUser()) {
      void allowNotifications()
        .catch(() => false)
        .then(() => check('foreground'));
      // The widget shows what waits without the permission to notify, too.
      void checkInBackground();
    }
    // Background pushes reach the app whether or not it may show notifications.
    void registerForPushes();
    const subscription = AppState.addEventListener('change', (state) => {
      if (state !== 'active') return;
      recordUse(new Date());
      check('foreground');
    });
    const ticking = running ? setInterval(() => check('clock'), RUNNING_CHECK_MS) : null;
    return () => {
      subscription.remove();
      if (ticking) clearInterval(ticking);
    };
    // A running replay's asOf changes every minute; its own timer checks then.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [connection, running ? replay?.runningSince : asOf, queries]);

  useEffect(() => {
    if (connection === null) return;
    const client = createApiClient(connection);
    // An update opened in the app no longer waits on the widget.
    return onDecisionsChange(
      () => void refreshWidget(client, readAsOf() ?? undefined, new Date()).catch(() => undefined)
    );
  }, [connection]);

  useEffect(() => {
    if (!response) return;
    const { eventId, digest, kind } = readResponse(response);
    if (digest) router.push('/updates');
    // The Event screen records the opening itself, with where it was opened from.
    else if (eventId !== null && kind === 'opened') {
      router.push({ pathname: '/event/[id]', params: { id: eventId, source: 'notification' } });
    } else recordAnswer(response);
    Notifications.clearLastNotificationResponse();
  }, [response]);
}

/** Whether the user opened the app, rather than iOS launching it in the background for a push or
 * a background check, whose task checks for updates itself; the app's use is a sensed context, so
 * a launch in the background must not count as one. AppState reads 'unknown' while a launch is
 * still inactive, so only 'background' means the user did not open it. */
function openedByUser(): boolean {
  return AppState.currentState !== 'background';
}
