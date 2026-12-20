import { createApiClient, type ApiClient } from '@disprop/shared';
import Storage from 'expo-sqlite/kv-store';

import type { Decision, Trigger } from '@/ambient/decisions';
import { deliver } from '@/ambient/deliver';
import { inbox, waiting } from '@/ambient/inbox';
import { settle } from '@/ambient/learn';
import { readPreferences } from '@/ambient/preferences';
import { sense } from '@/ambient/sensing';
import { store } from '@/ambient/store';
import { widgetContent } from '@/ambient/widget/content';
import PortfolioWidget from '@/ambient/widget/portfolio-widget';
import { readAsOf, readConnection } from '@/settings/settings';
import { checkForUpdates } from '@/updates/check';
import { notify, scheduleDigest } from '@/updates/notifications';

let inFlight: Promise<Decision[]> | null = null;

/** Checks the API for updates with the saved settings, from the app, a push or a background task,
 * and delivers them through the delivery policy; then settles what the user's responses decided
 * and refreshes the widget. Live use and replay keep separate checkpoints, so switching between
 * them never delivers the gap. A check asked for while one runs shares it, so that no two read
 * the same checkpoint, and its decisions carry the trigger of the check that ran. */
export function runUpdateCheck(trigger: Trigger): Promise<Decision[]> {
  inFlight ??= check(trigger).finally(() => {
    inFlight = null;
  });
  return inFlight;
}

async function check(trigger: Trigger): Promise<Decision[]> {
  const connection = readConnection();
  if (connection === null) return [];
  const client = createApiClient(connection);
  const now = new Date();
  const asOf = readAsOf(now) ?? undefined;
  const preferences = readPreferences();
  const key = asOf ? 'updates.checkpoint.replay' : 'updates.checkpoint.live';
  settle(store, now);
  const decisions = await checkForUpdates({
    fetchUpdates: async (since) => {
      const { data, error } = await client.GET('/v1/updates', {
        params: { query: { since, as_of: asOf } },
      });
      if (data === undefined) throw new Error(`updates failed: ${JSON.stringify(error)}`);
      return data;
    },
    deliver: (updates, moment) =>
      deliver(updates, {
        now,
        moment,
        replay: asOf !== undefined,
        trigger,
        preferences,
        random: Math.random,
        sense: () => sense(now, preferences),
        store,
        notify,
        scheduleDigest,
      }),
    checkpoint: {
      read: () => Storage.getItemSync(key),
      write: (moment) => Storage.setItemSync(key, moment),
    },
  });
  await refreshWidget(client, asOf, now).catch(() => undefined);
  return decisions;
}

/** Shows the portfolio's state and the waiting updates on the home-screen widget. */
export async function refreshWidget(
  client: ApiClient,
  asOf: string | undefined,
  now: Date
): Promise<void> {
  const { data } = await client.GET('/v1/portfolio', { params: { query: { as_of: asOf } } });
  if (data === undefined) return;
  PortfolioWidget.updateSnapshot(widgetContent(data, waiting(inbox(store, now))));
}
