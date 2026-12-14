import * as Battery from 'expo-battery';
import Storage from 'expo-sqlite/kv-store';
import { AppState } from 'react-native';

import type { Power } from '@/ambient/context';

// The phone's own state: charging and low power, whether the app is open, and when it last was.

const LAST_USE_KEY = 'ambient.lastUse';

const POWER: Record<Battery.BatteryState, Power> = {
  [Battery.BatteryState.UNKNOWN]: 'unknown',
  [Battery.BatteryState.UNPLUGGED]: 'unplugged',
  [Battery.BatteryState.CHARGING]: 'charging',
  [Battery.BatteryState.FULL]: 'full',
  // Android: plugged in, the battery not charging, as when it is held below full.
  [Battery.BatteryState.NOT_CHARGING]: 'full',
};

export async function sensePower(): Promise<{ power: Power; lowPower: boolean }> {
  const [state, lowPower] = await Promise.all([
    Battery.getBatteryStateAsync(),
    Battery.isLowPowerModeEnabledAsync(),
  ]);
  return { power: POWER[state], lowPower };
}

/** Records that the app is in use now; called whenever it comes to the foreground. */
export function recordUse(now: Date): void {
  Storage.setItemSync(LAST_USE_KEY, now.toISOString());
}

export function senseUse(now: Date): { foreground: boolean; minutesSinceUse: number | null } {
  const foreground = AppState.currentState === 'active';
  if (foreground) recordUse(now);
  const last = Storage.getItemSync(LAST_USE_KEY);
  return {
    foreground,
    minutesSinceUse: last ? (now.getTime() - Date.parse(last)) / 60_000 : null,
  };
}
