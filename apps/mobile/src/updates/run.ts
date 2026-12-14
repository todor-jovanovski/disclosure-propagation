import { createApiClient } from '@disprop/shared';
import Storage from 'expo-sqlite/kv-store';

import { deliveryPolicy } from '@/ambient/policy';
import { readAsOf, readConnection } from '@/settings/settings';
import { checkForUpdates } from '@/updates/check';
import { notify } from '@/updates/notifications';

/** Checks the API for updates with the saved settings, from the app or a background task. Live use
 * and replay keep separate checkpoints, so switching between them never notifies of the gap. */
export async function runUpdateCheck() {
  const connection = readConnection();
  if (connection === null) return [];
  const client = createApiClient(connection);
  const asOf = readAsOf() ?? undefined;
  const key = asOf ? 'updates.checkpoint.replay' : 'updates.checkpoint.live';
  return checkForUpdates({
    fetchUpdates: async (since) => {
      const { data, error } = await client.GET('/v1/updates', {
        params: { query: { since, as_of: asOf } },
      });
      if (data === undefined) throw new Error(`updates failed: ${JSON.stringify(error)}`);
      return data;
    },
    policy: deliveryPolicy,
    notify,
    checkpoint: {
      read: () => Storage.getItemSync(key),
      write: (moment) => Storage.setItemSync(key, moment),
    },
  });
}
