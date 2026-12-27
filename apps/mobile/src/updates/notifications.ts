import { formatMoment } from '@disprop/shared';
import {
  AndroidImportance,
  cancelScheduledNotificationAsync,
  DEFAULT_ACTION_IDENTIFIER,
  getPermissionsAsync,
  requestPermissionsAsync,
  scheduleNotificationAsync,
  SchedulableTriggerInputTypes,
  setNotificationCategoryAsync,
  setNotificationChannelAsync,
  setNotificationHandler,
  type NotificationResponse,
} from 'expo-notifications';
import { Platform } from 'react-native';

import type { Decision, ResponseKind } from '@/ambient/decisions';
import { updateTitle, type Update } from '@/ambient/deliver';
import { digestContent } from '@/ambient/digest';
import { URGENT } from '@/ambient/policies';

const CHANNEL = 'updates';
const CATEGORY = 'update';
const DIGEST = 'digest';
// The buttons on an update's notification, the user's direct word on the interruption.
const USEFUL = 'useful';
const NOT_NOW = 'not_now';
const DISMISSED = 'com.apple.UNNotificationDismissActionIdentifier';

// Notifications show while the app is open, too.
setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

/** Asks for permission to notify once, sets up the updates' channel and buttons, and says whether
 * the app may notify. */
export async function allowNotifications(): Promise<boolean> {
  if (Platform.OS === 'android') {
    await setNotificationChannelAsync(CHANNEL, {
      name: 'Updates',
      importance: AndroidImportance.HIGH,
    });
  }
  await setNotificationCategoryAsync(
    CATEGORY,
    [
      { identifier: USEFUL, buttonTitle: 'Useful', options: { opensAppToForeground: false } },
      { identifier: NOT_NOW, buttonTitle: 'Not now', options: { opensAppToForeground: false } },
    ],
    { customDismissAction: true }
  );
  const current = await getPermissionsAsync();
  if (current.granted || !current.canAskAgain) return current.granted;
  return (await requestPermissionsAsync()).granted;
}

/** Whether the app has the permission to notify. */
export async function mayNotify(): Promise<boolean> {
  return (await getPermissionsAsync()).granted;
}

/** A notification's content: only the Event, as push notifications must carry (spec 17). An
 * urgent update's notification is Time Sensitive, so it reaches the user through a Focus; the
 * others wait as Focus decides, since Focus is part of the user's context. */
export function notificationContent(update: Update) {
  return {
    title: updateTitle(update),
    body: `Filed ${formatMoment(update.at)}. Tap for the Event.`,
    data: { eventId: update.event.event_id, updateId: update.update_id },
    categoryIdentifier: CATEGORY,
    interruptionLevel:
      update.urgency.value >= URGENT ? ('timeSensitive' as const) : ('active' as const),
  };
}

/** Shows an update as a local notification at once. */
export async function notify(update: Update): Promise<void> {
  await scheduleNotificationAsync({
    content: notificationContent(update),
    trigger: Platform.OS === 'android' ? { channelId: CHANNEL } : null,
  });
}

/** Schedules the Digest notification at `at`, replacing the one scheduled for that time. Each
 * time has its own, so a Digest still pending at a time the user has since changed comes too. */
export async function scheduleDigest(decisions: Decision[], at: Date): Promise<void> {
  const identifier = `${DIGEST}-${at.toISOString()}`;
  await cancelScheduledNotificationAsync(identifier);
  if (!decisions.length) return;
  await scheduleNotificationAsync({
    identifier,
    content: {
      ...digestContent(decisions.map((decision) => decision.title)),
      data: { digest: true },
    },
    trigger: {
      type: SchedulableTriggerInputTypes.DATE,
      date: at,
      ...(Platform.OS === 'android' ? { channelId: CHANNEL } : {}),
    },
  });
}

/** What a response to a notification says: the Event it opens, or the Digest, and the user's
 * answer to an update's notification. */
export function readResponse(response: NotificationResponse): {
  eventId: string | null;
  digest: boolean;
  kind: ResponseKind | null;
} {
  const data = response.notification.request.content.data ?? {};
  const eventId = typeof data.eventId === 'string' ? data.eventId : null;
  const kinds: Record<string, ResponseKind> = {
    [DEFAULT_ACTION_IDENTIFIER]: 'opened',
    [USEFUL]: 'useful',
    [NOT_NOW]: 'not_now',
    [DISMISSED]: 'dismissed',
  };
  return {
    eventId,
    digest: data.digest === true,
    kind: eventId === null ? null : (kinds[response.actionIdentifier] ?? null),
  };
}
