import type { Update } from '@/ambient/deliver';
import { checkForUpdates, oneAtATime } from '@/updates/check';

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

/** Checks as `run.ts` does, over an API whose moment and feed the test moves. */
function harness(saved: string | null) {
  let start = saved;
  const delivered: string[] = [];
  const moments: string[] = [];
  const decided = new Set<string>();
  const run = (asOf: string, updates: Update[]) =>
    checkForUpdates({
      fetchUpdates: async () => ({ as_of: asOf, updates }),
      deliver: async (items, moment) => {
        const fresh = items.filter((item) => !decided.has(item.update_id));
        fresh.forEach((item) => decided.add(item.update_id));
        delivered.push(...fresh.map((item) => item.update_id));
        moments.push(moment);
        return [];
      },
      start: { read: () => start, write: (moment) => (start = moment) },
    });
  return { run, delivered, moments, start: () => start };
}

test('updates filed since the start are delivered oldest first', async () => {
  const check = harness('2022-04-28T00:00:00Z');

  await check.run('2022-04-29T00:00:00Z', [
    update('b', '2022-04-28T21:00:00Z'),
    update('a', '2022-04-28T20:00:00Z'),
    update('before', '2022-04-27T23:00:00Z'),
  ]);

  expect(check.delivered).toEqual(['a', 'b']);
  expect(check.moments).toEqual(['2022-04-29T00:00:00Z']);
  expect(check.start()).toBe('2022-04-28T00:00:00Z');
});

test('the first check only sets the start', async () => {
  const check = harness(null);
  const past = update('a', '2022-04-28T20:00:00Z');

  await check.run('2022-04-29T00:00:00Z', [past]);
  await check.run('2022-04-29T00:01:00Z', [past]);

  expect(check.delivered).toEqual([]);
  expect(check.start()).toBe('2022-04-29T00:00:00Z');
});

test('a filing that joins the feed after a check that followed it is still delivered', async () => {
  const check = harness('2022-04-28T00:00:00Z');

  // Accepted at 20:22:05, and read by the pipeline only after the user looked at 20:22:30.
  await check.run('2022-04-28T20:22:30Z', []);
  await check.run('2022-04-28T20:24:00Z', [update('late', '2022-04-28T20:22:05Z')]);

  expect(check.delivered).toEqual(['late']);
});

test('checks with the same settings share one, and another waits for it', async () => {
  const begun: string[] = [];
  const ends: (() => void)[] = [];
  const once = oneAtATime<string>();
  const task = (name: string) => () => {
    begun.push(name);
    return new Promise<string>((resolve) => ends.push(() => resolve(name)));
  };
  const settle = () => new Promise((resolve) => setTimeout(resolve, 0));

  const live = once('live', task('live'));
  const shared = once('live', task('live again'));
  const replay = once('replay', task('replay'));
  await settle();
  expect(begun).toEqual(['live']);

  ends[0]();
  expect([await live, await shared]).toEqual(['live', 'live']);
  await settle();
  expect(begun).toEqual(['live', 'replay']);

  ends[1]();
  expect(await replay).toBe('replay');
  await settle();
  void once('replay', task('replay later'));
  await settle();
  expect(begun).toEqual(['live', 'replay', 'replay later']);
});

test('a check that fails does not stop the one waiting for it', async () => {
  const once = oneAtATime<string>();

  const failed = once('live', () => Promise.reject(new Error('offline')));
  const next = once('replay', async () => 'delivered');

  await expect(failed).rejects.toThrow('offline');
  expect(await next).toBe('delivered');
});
