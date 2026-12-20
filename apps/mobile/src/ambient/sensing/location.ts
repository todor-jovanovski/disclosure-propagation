import * as Location from 'expo-location';
import * as TaskManager from 'expo-task-manager';

import type { Place } from '@/ambient/context';
import { currentPlace, learnPlaces, type LearnedPlace, type Sample } from '@/ambient/places';
import { SAMPLE_WINDOW_MS, store } from '@/ambient/store';

// Location samples for learning places, at a battery-light accuracy and only after moving 100 m,
// delivered in batches while the app is in the background. The phone reports nothing while the
// user stays put, which the stay detection in places.ts expects.

const TASK = 'disprop-location';
const FRESH_MS = 30 * 60_000;

type LocationTaskData = { locations: Location.LocationObject[] };

TaskManager.defineTask<LocationTaskData>(TASK, async ({ data, error }) => {
  if (error || !data) return;
  store.addSamples(data.locations.map(toSample));
});

function toSample(location: Location.LocationObject): Sample {
  return {
    at: location.timestamp,
    latitude: location.coords.latitude,
    longitude: location.coords.longitude,
    accuracy: location.coords.accuracy,
  };
}

/** Asks for location in the background, which learning places needs, and starts sampling. */
export async function startLearningPlaces(): Promise<boolean> {
  const foreground = await Location.requestForegroundPermissionsAsync();
  if (!foreground.granted) return false;
  const background = await Location.requestBackgroundPermissionsAsync();
  if (!background.granted) return false;
  if (!(await Location.hasStartedLocationUpdatesAsync(TASK))) {
    await Location.startLocationUpdatesAsync(TASK, {
      accuracy: Location.Accuracy.Balanced,
      distanceInterval: 100,
      deferredUpdatesInterval: 10 * 60_000,
      deferredUpdatesDistance: 100,
      pausesUpdatesAutomatically: false,
      showsBackgroundLocationIndicator: false,
      activityType: Location.ActivityType.Other,
      // Android keeps background updates only for a foreground service, which shows a notification.
      foregroundService: {
        notificationTitle: 'Learning your places',
        notificationBody: 'Locations stay on this phone.',
        killServiceOnDestroy: false,
      },
    });
  }
  return true;
}

export async function stopLearningPlaces(): Promise<void> {
  if (await Location.hasStartedLocationUpdatesAsync(TASK)) {
    await Location.stopLocationUpdatesAsync(TASK);
  }
}

/** The places learned from the samples kept. */
export function places(now: number): LearnedPlace[] {
  return learnPlaces(store.samples(now - SAMPLE_WINDOW_MS), store.labels());
}

/** Where the user is now, from the latest sample or the phone's last known location. */
export async function sensePlace(now: number): Promise<Place> {
  if (!(await Location.getForegroundPermissionsAsync()).granted) return 'unknown';
  const known = await Location.getLastKnownPositionAsync({ maxAge: FRESH_MS });
  if (known) store.addSamples([toSample(known)]);
  const recent = store.samples(now - FRESH_MS);
  return currentPlace(places(now), recent[recent.length - 1] ?? null, now);
}
