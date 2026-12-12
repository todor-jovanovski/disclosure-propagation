import { displayName, eventName, formatMoment, type components } from '@disprop/shared';

import type { DeliveryPolicy, Update } from '@/ambient/policy';

type Updates = components['schemas']['Updates'];

export type UpdateCheck = {
  /** The API's updates since a moment, as of the app's moment. */
  fetchUpdates: (since: string | undefined) => Promise<Updates>;
  policy: DeliveryPolicy;
  notify: (update: Update) => Promise<void>;
  /** The moment up to which updates were last checked, kept across launches. */
  checkpoint: { read: () => string | null; write: (moment: string) => void };
};

/** Fetches the updates since the last check and passes each through the delivery policy, oldest
 * first. The first check only sets the checkpoint, so the app never notifies of the past; so does
 * a check that finds the app's moment moved back before the checkpoint, as when a replay restarts.
 * Returns the updates that notified. */
export async function checkForUpdates({
  fetchUpdates,
  policy,
  notify,
  checkpoint,
}: UpdateCheck): Promise<Update[]> {
  const since = checkpoint.read();
  const response = await fetchUpdates(since ?? undefined);
  const notified: Update[] = [];
  if (since !== null && Date.parse(since) <= Date.parse(response.as_of)) {
    for (const update of [...response.updates].reverse()) {
      if ((await policy(update)) === 'notify') {
        await notify(update);
        notified.push(update);
      }
    }
  }
  checkpoint.write(response.as_of);
  return notified;
}

/** A notification's text: only the Event, as push notifications must carry (spec 17). */
export function notificationContent(update: Update) {
  const { event } = update;
  return {
    title: `${event.company.symbol ?? displayName(event.company)}: ${eventName(event)}`,
    body: `Filed ${formatMoment(update.at)}. Tap for the Event.`,
    data: { eventId: event.event_id },
  };
}
