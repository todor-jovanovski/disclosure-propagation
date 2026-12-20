import { unsensed, withinHours, type Context } from '@/ambient/context';
import type { Preferences } from '@/ambient/preferences';
import { senseCalendar } from '@/ambient/sensing/calendar';
import { sensePower, senseUse } from '@/ambient/sensing/device';
import { sensePlace } from '@/ambient/sensing/location';
import { senseMotion } from '@/ambient/sensing/motion';

/** The user's context now, from the sensors the user allowed; a sensor that fails or is off
 * reads as unknown rather than holding up the delivery. */
export async function sense(now: Date, preferences: Preferences): Promise<Context> {
  const minutes = now.getHours() * 60 + now.getMinutes();
  const base = unsensed(now, withinHours(minutes, preferences.quietStart, preferences.quietEnd));
  const fallback = <T>(promise: Promise<T>, value: T) => promise.catch(() => value);
  const [motion, place, calendar, power] = await Promise.all([
    preferences.sensors.motion ? fallback(senseMotion(), base.motion) : base.motion,
    preferences.sensors.location ? fallback(sensePlace(now.getTime()), base.place) : base.place,
    preferences.sensors.calendar
      ? fallback(senseCalendar(now), { busy: null, minutesToNextEvent: null })
      : { busy: null, minutesToNextEvent: null },
    fallback(sensePower(), { power: base.power, lowPower: false }),
  ]);
  return { ...base, motion, place, ...calendar, ...power, ...senseUse(now) };
}
