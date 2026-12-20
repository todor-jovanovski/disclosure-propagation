// The user's context as the phone senses it when an update arrives (spec 16.2). Raw readings, such
// as coordinates, stay in the sensing modules on the device; a Context holds only what the
// delivery policy reads, and only it enters the decision log.

/** How the user is moving, from the phone's motion activity. */
export type Motion = 'stationary' | 'walking' | 'running' | 'cycling' | 'automotive' | 'unknown';

/** The semantic place the user is at: one learned on the device and labeled home or work, another
 * learned place, a place not learned (elsewhere), or unknown without a recent location. */
export type Place = 'home' | 'work' | 'other' | 'elsewhere' | 'unknown';

export type Power = 'charging' | 'full' | 'unplugged' | 'unknown';

export type Context = {
  /** When it was sensed, ISO 8601 by the phone's clock. */
  at: string;
  /** The local hour of the day, 0 to 24, and the local weekday, 0 for Sunday. */
  hour: number;
  weekday: number;
  motion: Motion;
  place: Place;
  /** In a calendar event that keeps the user busy, and the minutes until the next one starts; null
   * without calendar access. */
  busy: boolean | null;
  minutesToNextEvent: number | null;
  power: Power;
  lowPower: boolean;
  /** The app is open on the screen, and the minutes since it last was; iOS does not tell apps
   * whether the screen is on, so app use stands in for it. */
  foreground: boolean;
  minutesSinceUse: number | null;
  /** Within the user's quiet hours. */
  quiet: boolean;
};

/** A context with nothing sensed, for when sensing is off. */
export function unsensed(at: Date, quiet: boolean): Context {
  return {
    at: at.toISOString(),
    hour: at.getHours() + at.getMinutes() / 60,
    weekday: at.getDay(),
    motion: 'unknown',
    place: 'unknown',
    busy: null,
    minutesToNextEvent: null,
    power: 'unknown',
    lowPower: false,
    foreground: false,
    minutesSinceUse: null,
    quiet,
  };
}

/** Whether a local time of day, as minutes past midnight, falls in the window from `start` to
 * `end` ('HH:MM'), which may wrap past midnight. */
export function withinHours(minutes: number, start: string, end: string): boolean {
  const from = minutesOf(start);
  const to = minutesOf(end);
  return from <= to ? minutes >= from && minutes < to : minutes >= from || minutes < to;
}

/** Minutes past midnight of a time written 'HH:MM'. */
export function minutesOf(time: string): number {
  const [hours, minutes] = time.split(':').map(Number);
  return hours * 60 + minutes;
}
