import { createApiClient } from '@disprop/shared';
import Constants from 'expo-constants';
import Storage from 'expo-sqlite/kv-store';
import {
  BackgroundNotificationTaskResult,
  dismissNotificationAsync,
  getExpoPushTokenAsync,
  registerTaskAsync,
  type NotificationResponse,
  type NotificationTaskPayload,
} from 'expo-notifications';
import * as TaskManager from 'expo-task-manager';
import { Platform } from 'react-native';

import { respond } from '@/ambient/learn';
import { store } from '@/ambient/store';
import { readConnection } from '@/settings/settings';
import { readResponse } from '@/updates/notifications';
import { runUpdateCheck } from '@/updates/run';

// Silent pushes from the live pipeline (ADR-0025): a push carries nothing but wakes the app, which
// checks the updates feed and decides on the device how each update reaches the user, so decision
// moments follow the filings rather than the user's own use of the phone.

const TASK = 'disprop-push';
const SETUP_KEY = 'push.setup';

TaskManager.defineTask<NotificationTaskPayload>(TASK, async ({ data }) => {
  // On Android a notification's buttons also run the task while the app is in the background.
  if (data && 'actionIdentifier' in data) {
    recordAnswer(data);
    return BackgroundNotificationTaskResult.NoData;
  }
  try {
    const decisions = await runUpdateCheck('push');
    return decisions.length
      ? BackgroundNotificationTaskResult.NewData
      : BackgroundNotificationTaskResult.NoData;
  } catch {
    return BackgroundNotificationTaskResult.Failed;
  }
});

/** Records the user's answer to an update's notification from its buttons or its dismissal, and
 * clears the notification, which Android keeps after a button that opens nothing. */
export function recordAnswer(response: NotificationResponse): void {
  const { eventId, kind } = readResponse(response);
  if (eventId === null || kind === null || kind === 'opened') return;
  respond(store, eventId, kind, 'notification', new Date());
  void dismissNotificationAsync(response.notification.request.identifier).catch(() => undefined);
}

/** The Expo project pushes go through, once `eas init` has set one in the app's config. */
export function pushProject(): string | null {
  const configured = Constants.expoConfig?.extra?.eas?.projectId ?? Constants.easConfig?.projectId;
  return typeof configured === 'string' && configured ? configured : null;
}

export type PushSetup = 'registered' | 'no project' | 'not connected' | 'failed';

/** Lets pushes wake the app and registers this device's push token with the API. The app does so
 * on every launch, since the token can change; without an Expo project it relies on the system's
 * background checks alone. Settings shows how the latest attempt went. */
export async function registerForPushes(): Promise<PushSetup> {
  const setup = await register().catch(() => 'failed' as const);
  Storage.setItemSync(SETUP_KEY, setup);
  return setup;
}

/** How the latest registration for pushes went, or null before the first. */
export function readPushSetup(): PushSetup | null {
  return Storage.getItemSync(SETUP_KEY) as PushSetup | null;
}

async function register(): Promise<PushSetup> {
  // Any background push runs the check, also one sent to the device by other means.
  await registerTaskAsync(TASK);
  const projectId = pushProject();
  if (projectId === null) return 'no project';
  const connection = readConnection();
  if (connection === null) return 'not connected';
  const { data: token } = await getExpoPushTokenAsync({ projectId });
  const { error } = await createApiClient(connection).PUT('/v1/devices', {
    body: { push_token: token, platform: Platform.OS === 'android' ? 'android' : 'ios' },
  });
  return error === undefined ? 'registered' : 'failed';
}
