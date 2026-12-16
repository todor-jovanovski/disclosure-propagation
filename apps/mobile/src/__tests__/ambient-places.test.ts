import { currentPlace, distance, learnPlaces, type Sample } from '@/ambient/places';

// Times are read as UTC so that the test does not depend on the machine's time zone.
const utc = (at: number) => {
  const date = new Date(at);
  return { hour: date.getUTCHours() + date.getUTCMinutes() / 60, weekday: date.getUTCDay() };
};
const HOME = { latitude: 41.9981, longitude: 21.4254 };
// About 2 km away.
const WORK = { latitude: 42.0161, longitude: 21.4254 };
const HOUR = 3_600_000;

function sample(where: typeof HOME, at: number, jitter = 0): Sample {
  return { at, latitude: where.latitude + jitter, longitude: where.longitude, accuracy: 20 };
}

/** A week of nights at home and office days at work, Monday 2 January 2023 on. */
function week(): Sample[] {
  const samples: Sample[] = [];
  for (let day = 0; day < 5; day += 1) {
    const midnight = Date.UTC(2023, 0, 2 + day);
    samples.push(sample(HOME, midnight - 4 * HOUR), sample(HOME, midnight + 2 * HOUR, 0.0003));
    samples.push(sample(WORK, midnight + 9 * HOUR), sample(WORK, midnight + 12 * HOUR, 0.0002));
    samples.push(sample(HOME, midnight + 18 * HOUR));
  }
  return samples;
}

test('places are home where the nights are spent and work where the office hours are', () => {
  const places = learnPlaces(week(), [], utc);

  const home = places.find((place) => place.label === 'home')!;
  const work = places.find((place) => place.label === 'work')!;
  expect(distance(home, HOME)).toBeLessThan(100);
  expect(distance(work, WORK)).toBeLessThan(100);
  expect(home.hours.night).toBeGreaterThan(20);
  expect(work.hours.workday).toBeGreaterThan(20);
});

test('a label the user confirms survives relearning', () => {
  const places = learnPlaces(week(), [{ ...WORK, label: 'other' }], utc);

  const atWork = places.find((place) => distance(place, WORK) < 100)!;
  expect([atWork.label, atWork.confirmed]).toEqual(['other', true]);
});

test('the current place needs a fresh location near a learned place', () => {
  const places = learnPlaces(week(), [], utc);
  const now = Date.UTC(2023, 0, 9, 10);

  expect(currentPlace(places, sample(WORK, now - 5 * 60_000), now)).toBe('work');
  expect(currentPlace(places, sample(WORK, now - 2 * HOUR), now)).toBe('unknown');
  expect(currentPlace(places, sample({ latitude: 41.9, longitude: 21.5 }, now), now)).toBe(
    'elsewhere'
  );
  expect(currentPlace(places, null, now)).toBe('unknown');
});
