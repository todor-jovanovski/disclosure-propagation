import { minutesOf } from '@/ambient/context';

// The Digest: a scheduled summary of the updates that were not urgent enough to interrupt the
// user, delivered as one notification at the user's Digest times.

/** The first of the daily Digest times ('HH:MM', local) after `now`. */
export function nextDigest(now: Date, times: string[]): Date {
  const candidates = [0, 1].flatMap((days) =>
    times.map((time) => {
      const at = new Date(now);
      at.setDate(at.getDate() + days);
      at.setHours(0, minutesOf(time), 0, 0);
      return at;
    })
  );
  return candidates
    .filter((at) => at.getTime() > now.getTime())
    .reduce((first, at) => (at < first ? at : first));
}

const LISTED = 3;

/** The Digest notification for the titles of its updates, most urgent first. */
export function digestContent(titles: string[]) {
  const shown = titles.slice(0, LISTED).join(', ');
  const more = titles.length > LISTED ? `, and ${titles.length - LISTED} more` : '';
  return {
    title: titles.length === 1 ? 'Digest: 1 update' : `Digest: ${titles.length} updates`,
    body: `${shown}${more}.`,
  };
}
