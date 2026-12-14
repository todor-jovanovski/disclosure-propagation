import type { Update } from '@/ambient/policy';
import { checkForUpdates, notificationContent } from '@/updates/check';

function update(id: string, at: string): Update {
  return {
    update_id: id,
    kind: 'release',
    at,
    relation: 'holding',
    via: null,
    role: null,
    urgency: { kind: 'baseline', value: 0.5, exposure: 0.5, hours_to_session: 0 },
    event: {
      event_id: id,
      company: { cik: 1, symbol: 'AAPL', name: 'Apple Inc.' },
      event_class: 'earnings',
      material_kinds: [],
      event_date: '2022-04-28',
      day0: '2022-04-29',
      window_end: '2022-04-29',
      first_accepted_at: at,
      disclosures: [],
    },
  };
}

function harness(saved: string | null, asOf: string, updates: Update[]) {
  let checkpoint = saved;
  const notified: string[] = [];
  const asked: (string | undefined)[] = [];
  const run = () =>
    checkForUpdates({
      fetchUpdates: async (since) => {
        asked.push(since);
        return { as_of: asOf, updates };
      },
      policy: async () => 'notify',
      notify: async (item) => void notified.push(item.update_id),
      checkpoint: { read: () => checkpoint, write: (moment) => (checkpoint = moment) },
    });
  return { run, notified, asked, checkpoint: () => checkpoint };
}

test('updates since the checkpoint notify oldest first and move the checkpoint', async () => {
  const later = update('b', '2022-04-28T21:00:00Z');
  const earlier = update('a', '2022-04-28T20:00:00Z');
  const check = harness('2022-04-28T00:00:00Z', '2022-04-29T00:00:00Z', [later, earlier]);

  await check.run();

  expect(check.asked).toEqual(['2022-04-28T00:00:00Z']);
  expect(check.notified).toEqual(['a', 'b']);
  expect(check.checkpoint()).toBe('2022-04-29T00:00:00Z');
});

test('the first check only sets the checkpoint', async () => {
  const check = harness(null, '2022-04-29T00:00:00Z', [update('a', '2022-04-28T20:00:00Z')]);

  await check.run();

  expect(check.notified).toEqual([]);
  expect(check.checkpoint()).toBe('2022-04-29T00:00:00Z');
});

test('a moment moved back restarts from there without notifying', async () => {
  const check = harness('2022-06-01T00:00:00Z', '2022-04-29T00:00:00Z', []);

  await check.run();

  expect(check.notified).toEqual([]);
  expect(check.checkpoint()).toBe('2022-04-29T00:00:00Z');
});

test('notifications name only the Event', () => {
  const content = notificationContent(update('a', '2022-04-28T20:30:00Z'));

  expect(content.title).toBe('AAPL: Earnings Event');
  expect(content.data).toEqual({ eventId: 'a' });
});
