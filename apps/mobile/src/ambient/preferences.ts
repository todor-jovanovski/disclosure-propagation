import Storage from 'expo-sqlite/kv-store';

import type { PolicyName } from '@/ambient/policies';

// The user's delivery preferences (spec 16.1, Settings): quiet hours, Digest times, the policy in
// use with its exploration, and which context the app may sense.

export type Sensor = 'motion' | 'location' | 'calendar';

export type Preferences = {
  /** Local times 'HH:MM'; quiet hours may wrap past midnight. */
  quietStart: string;
  quietEnd: string;
  digestTimes: string[];
  policy: PolicyName;
  /** The share of decisions spread over every mode, so that the log supports offline
   * evaluation of other policies. */
  exploration: number;
  sensors: Record<Sensor, boolean>;
};

export const DEFAULTS: Preferences = {
  quietStart: '22:00',
  quietEnd: '07:00',
  digestTimes: ['08:00', '18:00'],
  policy: 'rules',
  exploration: 0.1,
  sensors: { motion: false, location: false, calendar: false },
};

const KEY = 'ambient.preferences';

export function readPreferences(): Preferences {
  const saved = Storage.getItemSync(KEY);
  if (!saved) return DEFAULTS;
  const parsed = JSON.parse(saved) as Partial<Preferences>;
  return { ...DEFAULTS, ...parsed, sensors: { ...DEFAULTS.sensors, ...parsed.sensors } };
}

export function savePreferences(preferences: Preferences): void {
  Storage.setItemSync(KEY, JSON.stringify(preferences));
}

/** A time typed as 'H:MM' or 'HH:MM', or null when it is not one. */
export function parseTime(text: string): string | null {
  const match = /^(\d{1,2}):(\d{2})$/.exec(text.trim());
  if (!match) return null;
  const [hours, minutes] = [Number(match[1]), Number(match[2])];
  if (hours > 23 || minutes > 59) return null;
  return `${String(hours).padStart(2, '0')}:${match[2]}`;
}
