import * as Location from 'expo-location';
import { MotionActivityConfidence, type MotionActivityState } from 'expo-location';

import type { Motion } from '@/ambient/context';

// Motion activity from the phone's motion coprocessor (CMMotionActivity on iOS, Activity
// Recognition on Android), through expo-location.

const TIMEOUT_MS = 3000;
// When several activities are detected, the one that most constrains the user counts.
const ORDER: Motion[] = ['automotive', 'cycling', 'running', 'walking', 'stationary'];

export async function allowMotion(): Promise<boolean> {
  const current = await Location.getMotionActivityPermissionsAsync();
  if (current.granted || !current.canAskAgain) return current.granted;
  return (await Location.requestMotionActivityPermissionsAsync()).granted;
}

export async function senseMotion(): Promise<Motion> {
  if (!(await Location.getMotionActivityPermissionsAsync()).granted) return 'unknown';
  const { activities } = await Location.getMotionActivityAsync({ timeout: TIMEOUT_MS });
  const states: Partial<Record<string, MotionActivityState>> = activities;
  return (
    ORDER.find((motion) => {
      const state = states[motion];
      return state?.detected && state.confidence !== MotionActivityConfidence.Low;
    }) ?? 'unknown'
  );
}
