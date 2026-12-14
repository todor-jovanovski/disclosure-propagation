import type { Place } from '@/ambient/context';

// Semantic places learned on the device from the phone's own location samples, which never leave
// it: the samples are grouped into stays (Li et al. 2008), the stays into places, and a place is
// labeled home where the user spends the night and work where they spend weekday office hours.
// The user can confirm or change a label; the decision log records only the label.

export type Sample = { at: number; latitude: number; longitude: number; accuracy: number | null };

export type Label = 'home' | 'work' | 'other';

export type LearnedPlace = {
  latitude: number;
  longitude: number;
  label: Label;
  /** Whether the user set the label rather than the learner. */
  confirmed: boolean;
  /** Hours spent there by time of week over the samples kept. */
  hours: { night: number; workday: number; other: number };
};

/** A label the user set, kept by where the place is so that it survives relearning. */
export type ConfirmedLabel = { latitude: number; longitude: number; label: Label };

/** The local hour (0 to 24) and weekday (0 for Sunday) of a time. */
export type LocalTime = (at: number) => { hour: number; weekday: number };

const STAY_RADIUS_M = 150;
const STAY_MINUTES = 10;
export const PLACE_RADIUS_M = 150;
// Without movement the phone reports no new location, so a stay lasts until the next sample away
// from it, but no longer than this, in case the phone was off.
const LONGEST_STAY_HOURS = 14;
const LABEL_HOURS = 3;
// A location this old says nothing about where the user is now.
const FRESH_MINUTES = 30;
const STEP_MINUTES = 15;

const MINUTE = 60_000;
const HOUR = 60 * MINUTE;

const localTime: LocalTime = (at) => {
  const date = new Date(at);
  return { hour: date.getHours() + date.getMinutes() / 60, weekday: date.getDay() };
};

/** The places in the samples, with labels learned or confirmed. */
export function learnPlaces(
  samples: Sample[],
  confirmed: ConfirmedLabel[] = [],
  local: LocalTime = localTime
): LearnedPlace[] {
  type Cluster = { latitude: number; longitude: number; weight: number } & LearnedPlace['hours'];
  const clusters: Cluster[] = [];
  for (const stay of stays(samples)) {
    const hours = { night: 0, workday: 0, other: 0 };
    for (let at = stay.from; at < stay.to; at += STEP_MINUTES * MINUTE) {
      hours[slot(local(at))] += Math.min(STEP_MINUTES * MINUTE, stay.to - at) / HOUR;
    }
    const weight = (stay.to - stay.from) / HOUR;
    const near = clusters.find((cluster) => distance(cluster, stay) <= PLACE_RADIUS_M);
    if (near) {
      near.latitude =
        (near.latitude * near.weight + stay.latitude * weight) / (near.weight + weight);
      near.longitude =
        (near.longitude * near.weight + stay.longitude * weight) / (near.weight + weight);
      near.weight += weight;
      near.night += hours.night;
      near.workday += hours.workday;
      near.other += hours.other;
    } else {
      clusters.push({ latitude: stay.latitude, longitude: stay.longitude, weight, ...hours });
    }
  }
  const home = mostHours(clusters, 'night', []);
  const work = mostHours(clusters, 'workday', home ? [home] : []);
  return clusters.map((cluster) => {
    const label = confirmed.find((item) => distance(item, cluster) <= PLACE_RADIUS_M);
    return {
      latitude: cluster.latitude,
      longitude: cluster.longitude,
      label: label?.label ?? (cluster === home ? 'home' : cluster === work ? 'work' : 'other'),
      confirmed: label !== undefined,
      hours: { night: cluster.night, workday: cluster.workday, other: cluster.other },
    };
  });
}

/** Where the user is now, from the latest sample and the learned places. */
export function currentPlace(places: LearnedPlace[], latest: Sample | null, now: number): Place {
  if (latest === null || now - latest.at > FRESH_MINUTES * MINUTE) return 'unknown';
  const slack = Math.min(latest.accuracy ?? 0, 100);
  const near = places
    .map((place) => ({ place, meters: distance(place, latest) }))
    .filter(({ meters }) => meters <= PLACE_RADIUS_M + slack)
    .sort((a, b) => a.meters - b.meters)[0];
  return near ? near.place.label : 'elsewhere';
}

type Stay = { latitude: number; longitude: number; from: number; to: number };

/** Runs of samples within STAY_RADIUS_M of the run's first that last STAY_MINUTES or more. */
function stays(samples: Sample[]): Stay[] {
  const ordered = [...samples].sort((a, b) => a.at - b.at);
  const result: Stay[] = [];
  let start = 0;
  while (start < ordered.length) {
    let end = start + 1;
    while (end < ordered.length && distance(ordered[start], ordered[end]) <= STAY_RADIUS_M) {
      end += 1;
    }
    const run = ordered.slice(start, end);
    const from = run[0].at;
    const next = ordered[end]?.at ?? run[run.length - 1].at;
    const to = Math.min(next, from + LONGEST_STAY_HOURS * HOUR);
    if (to - from >= STAY_MINUTES * MINUTE) {
      result.push({
        latitude: average(run.map((sample) => sample.latitude)),
        longitude: average(run.map((sample) => sample.longitude)),
        from,
        to,
      });
    }
    start = end;
  }
  return result;
}

/** Night is 22:00 to 06:00, the workday 09:00 to 17:00 on Monday to Friday. */
function slot({ hour, weekday }: { hour: number; weekday: number }) {
  if (hour >= 22 || hour < 6) return 'night' as const;
  if (weekday >= 1 && weekday <= 5 && hour >= 9 && hour < 17) return 'workday' as const;
  return 'other' as const;
}

function mostHours<T extends { night: number; workday: number }>(
  clusters: T[],
  key: 'night' | 'workday',
  excluded: T[]
): T | undefined {
  return clusters
    .filter((cluster) => !excluded.includes(cluster) && cluster[key] >= LABEL_HOURS)
    .sort((a, b) => b[key] - a[key])[0];
}

function average(values: number[]): number {
  return values.reduce((sum, value) => sum + value, 0) / values.length;
}

/** Meters between two points on the Earth (haversine). */
export function distance(
  a: { latitude: number; longitude: number },
  b: { latitude: number; longitude: number }
): number {
  const radians = Math.PI / 180;
  const dLat = (b.latitude - a.latitude) * radians;
  const dLon = (b.longitude - a.longitude) * radians;
  const h =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(a.latitude * radians) * Math.cos(b.latitude * radians) * Math.sin(dLon / 2) ** 2;
  return 2 * 6_371_000 * Math.asin(Math.sqrt(h));
}
