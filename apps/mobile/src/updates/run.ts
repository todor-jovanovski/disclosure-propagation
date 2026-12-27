import { createApiClient, type ApiClient } from '@disprop/shared';
import Storage from 'expo-sqlite/kv-store';

import type { Decision, Trigger } from '@/ambient/decisions';
import { deliver, forgetReplayed } from '@/ambient/deliver';
import { inbox, waiting } from '@/ambient/inbox';
import { settle } from '@/ambient/learn';
import { readPreferences } from '@/ambient/preferences';
import { sense } from '@/ambient/sensing';
import { store } from '@/ambient/store';
import { widgetContent } from '@/ambient/widget/content';
import PortfolioWidget from '@/ambient/widget/portfolio-widget';
import { readAsOf, readConnection, readReplay, type Replay } from '@/settings/settings';
import { checkForUpdates, oneAtATime } from '@/updates/check';
import { mayNotify, notify, scheduleDigest } from '@/updates/notifications';

const LIVE_START = 'updates.start.live';
const LATEST_REPLAY = 'updates.replay';
// The most the API gives at once; the past day of a portfolio stays far below it.
const LIMIT = 200;

const checks = oneAtATime<Decision[]>();

/** Checks the API for updates with the saved settings, from the app, a push or a background task,
 * and delivers them through the delivery policy; then settles what the user's responses decided
 * and refreshes the widget. A check asked for while one runs with the same settings shares it,
 * and its decisions carry the trigger of the check that ran; one with other settings, as when a
 * replay has just begun, follows it. */
export function runUpdateCheck(trigger: Trigger): Promise<Decision[]> {
  const settings = JSON.stringify([readConnection()?.baseUrl, readReplay()]);
  return checks(settings, () => check(trigger));
}

async function check(trigger: Trigger): Promise<Decision[]> {
  const connection = readConnection();
  if (connection === null) return [];
  const client = createApiClient(connection);
  const now = new Date();
  const replay = readReplay();
  const asOf = readAsOf(now) ?? undefined;
  const preferences = readPreferences();
  settle(store, now);
  if (replay !== null) await beginReplay(replay, now);
  const allowed = await mayNotify();
  const decisions = await checkForUpdates({
    fetchUpdates: async () => {
      const { data, error } = await client.GET('/v1/updates', {
        params: { query: { as_of: asOf, limit: LIMIT } },
      });
      if (data === undefined) throw new Error(`updates failed: ${JSON.stringify(error)}`);
      return data;
    },
    deliver: (updates, moment) =>
      deliver(updates, {
        now,
        moment,
        replay: replay !== null,
        trigger,
        preferences,
        mayNotify: allowed,
        random: Math.random,
        sense: () => sense(now, preferences),
        store,
        notify,
        scheduleDigest,
      }),
    // A replay starts at its own moment, so that a slow first check misses nothing.
    start: {
      read: () => (replay ? replay.moment : Storage.getItemSync(LIVE_START)),
      write: (moment) => Storage.setItemSync(LIVE_START, moment),
    },
  });
  await refreshWidget(client, asOf, now).catch(() => undefined);
  return decisions;
}

/** Makes room for a replay's updates when it begins: they were decided already if an earlier
 * replay went past its moment. */
async function beginReplay(replay: Replay, now: Date): Promise<void> {
  const begun = JSON.stringify(replay);
  if (Storage.getItemSync(LATEST_REPLAY) === begun) return;
  await forgetReplayed(replay.moment, { now, store, scheduleDigest });
  Storage.setItemSync(LATEST_REPLAY, begun);
}

/** Shows the portfolio's state and the waiting updates on the home-screen widget. */
export async function refreshWidget(
  client: ApiClient,
  asOf: string | undefined,
  now: Date
): Promise<void> {
  const { data } = await client.GET('/v1/portfolio', { params: { query: { as_of: asOf } } });
  if (data === undefined) return;
  const unopened = waiting(inbox(store, now, asOf !== undefined));
  PortfolioWidget.updateSnapshot(widgetContent(data, unopened));
}
