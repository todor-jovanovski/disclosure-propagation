import type { components } from '@disprop/shared';

import type { Decision } from '@/ambient/decisions';
import type { Update } from '@/ambient/deliver';

type Updates = components['schemas']['Updates'];

export type UpdateCheck = {
  /** The API's updates since a moment, as of the app's moment. */
  fetchUpdates: (since: string | undefined) => Promise<Updates>;
  /** Delivers new updates, oldest first, as known at the API's moment. */
  deliver: (updates: Update[], moment: string) => Promise<Decision[]>;
  /** The moment up to which updates were last checked, kept across launches. */
  checkpoint: { read: () => string | null; write: (moment: string) => void };
};

/** Fetches the updates since the last check and passes them to the delivery policy, oldest first.
 * The first check only sets the checkpoint, so the app never delivers the past; so does a check
 * that finds the app's moment moved back before the checkpoint, as when a replay restarts.
 * Returns the delivery decisions. */
export async function checkForUpdates({
  fetchUpdates,
  deliver,
  checkpoint,
}: UpdateCheck): Promise<Decision[]> {
  const since = checkpoint.read();
  const response = await fetchUpdates(since ?? undefined);
  let decisions: Decision[] = [];
  if (since !== null && Date.parse(since) <= Date.parse(response.as_of)) {
    decisions = await deliver([...response.updates].reverse(), response.as_of);
  }
  checkpoint.write(response.as_of);
  return decisions;
}
