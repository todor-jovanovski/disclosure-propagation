import { File, Paths } from 'expo-file-system';
import * as Sharing from 'expo-sharing';

import { store } from '@/ambient/store';

/** Writes the decision log and the responses as JSON Lines and opens the share sheet, so that the
 * user can take the log off the device for the evaluation. The log holds the context the policy
 * read, such as "home" or "walking", but no locations. */
export async function exportLog(now: Date): Promise<void> {
  const { decisions, responses } = store.everything();
  const lines = [
    ...decisions.map((decision) => JSON.stringify({ type: 'decision', ...decision })),
    ...responses.map((response) => JSON.stringify({ type: 'response', ...response })),
  ];
  const file = new File(
    Paths.cache,
    `disprop-delivery-log-${now.toISOString().slice(0, 10)}.jsonl`
  );
  file.create({ overwrite: true });
  await file.write(`${lines.join('\n')}\n`);
  await Sharing.shareAsync(file.uri, {
    mimeType: 'application/x-ndjson',
    dialogTitle: 'Delivery log',
  });
}
