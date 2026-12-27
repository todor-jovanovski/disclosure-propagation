import type { components } from '@disprop/shared';

import type { Decision } from '@/ambient/decisions';
import type { Update } from '@/ambient/deliver';

type Updates = components['schemas']['Updates'];

export type UpdateCheck = {
  /** The past day's updates as of the app's moment, latest first. */
  fetchUpdates: () => Promise<Updates>;
  /** Delivers those of the updates not decided before, as known at the API's moment. */
  deliver: (updates: Update[], moment: string) => Promise<Decision[]>;
  /** The moment that deliveries start from, null before the first check. */
  start: { read: () => string | null; write: (moment: string) => void };
};

/** Fetches the past day's updates and passes them to the delivery policy, oldest first, which
 * delivers those it has not decided yet; returns its decisions.
 *
 * It asks for a day rather than for what is newer than the last check, because a filing joins the
 * feed a while after its acceptance: minutes, or hours when only EDGAR's daily index lists it. A
 * check in between would otherwise pass it by for good. Nothing filed before the start is
 * delivered, and the first check sets it, so the app never delivers the past. */
export async function checkForUpdates({
  fetchUpdates,
  deliver,
  start,
}: UpdateCheck): Promise<Decision[]> {
  const { updates, as_of: moment } = await fetchUpdates();
  const from = start.read();
  if (from === null) {
    start.write(moment);
    return [];
  }
  const since = Date.parse(from);
  return deliver(updates.filter((update) => Date.parse(update.at) > since).reverse(), moment);
}

/** Runs one task at a time: a call shares the one running when it is for the same key, and
 * otherwise waits for it to end and then runs its own. */
export function oneAtATime<T>(): (key: string, task: () => Promise<T>) => Promise<T> {
  let running: { key: string; result: Promise<T> } | null = null;
  return (key, task) => {
    if (running?.key === key) return running.result;
    const before: Promise<unknown> = running?.result ?? Promise.resolve();
    const mine = { key, result: before.then(task, task) };
    running = mine;
    const done = () => {
      if (running === mine) running = null;
    };
    mine.result.then(done, done);
    return mine.result;
  };
}
