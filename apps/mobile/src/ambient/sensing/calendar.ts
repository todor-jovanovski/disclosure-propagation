import * as Calendar from 'expo-calendar';

// Calendar availability: whether an event that keeps the user busy is on now, and how soon the
// next one starts. Only these two facts leave this module; titles and attendees are never read.

const LOOKAHEAD_MS = 2 * 60 * 60_000;

export async function allowCalendar(): Promise<boolean> {
  const current = await Calendar.getCalendarPermissions();
  if (current.granted || !current.canAskAgain) return current.granted;
  return (await Calendar.requestCalendarPermissions()).granted;
}

export async function senseCalendar(
  now: Date
): Promise<{ busy: boolean | null; minutesToNextEvent: number | null }> {
  if (!(await Calendar.getCalendarPermissions()).granted) {
    return { busy: null, minutesToNextEvent: null };
  }
  const calendars = await Calendar.getCalendars(Calendar.EntityTypes.EVENT);
  const events = await Calendar.listEvents(calendars, now, new Date(now.getTime() + LOOKAHEAD_MS));
  const timed = events
    .filter((event) => !event.allDay && event.availability !== Calendar.Availability.FREE)
    .map((event) => ({
      start: Date.parse(String(event.startDate)),
      end: Date.parse(String(event.endDate)),
    }));
  const busy = timed.some(({ start, end }) => start <= now.getTime() && end > now.getTime());
  const next = timed
    .map(({ start }) => start)
    .filter((start) => start > now.getTime())
    .sort((a, b) => a - b)[0];
  return {
    busy,
    minutesToNextEvent: next === undefined ? null : (next - now.getTime()) / 60_000,
  };
}
