import {
  AndroidImportance,
  getPermissionsAsync,
  requestPermissionsAsync,
  scheduleNotificationAsync,
  setNotificationChannelAsync,
  setNotificationHandler,
  type NotificationResponse,
} from 'expo-notifications';
import { Platform } from 'react-native';

import type { Update } from '@/ambient/policy';
import { notificationContent } from '@/updates/check';

const CHANNEL = 'updates';

// Notifications show while the app is open, too.
setNotificationHandler({
  handleNotification: async () => ({
    shouldShowBanner: true,
    shouldShowList: true,
    shouldPlaySound: true,
    shouldSetBadge: false,
  }),
});

/** Asks for permission to notify once, and says whether the app may. */
export async function allowNotifications(): Promise<boolean> {
  if (Platform.OS === 'android') {
    await setNotificationChannelAsync(CHANNEL, {
      name: 'Updates',
      importance: AndroidImportance.HIGH,
    });
  }
  const current = await getPermissionsAsync();
  if (current.granted || !current.canAskAgain) return current.granted;
  return (await requestPermissionsAsync()).granted;
}

/** Shows an update as a local notification at once. */
export async function notify(update: Update): Promise<void> {
  await scheduleNotificationAsync({
    content: notificationContent(update),
    trigger: Platform.OS === 'android' ? { channelId: CHANNEL } : null,
  });
}

/** The Event a tapped notification names, if any. */
export function tappedEventId(response: NotificationResponse): string | null {
  const eventId = response.notification.request.content.data?.eventId;
  return typeof eventId === 'string' ? eventId : null;
}
