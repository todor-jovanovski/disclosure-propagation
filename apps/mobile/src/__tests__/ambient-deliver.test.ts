import { seeded } from '@/ambient/bandit';
import { unsensed, type Context } from '@/ambient/context';
import type { Decision, Response } from '@/ambient/decisions';
import {
  deliver,
  forgetReplayed,
  updateTitle,
  type Delivery,
  type Update,
} from '@/ambient/deliver';
import { inbox, waiting } from '@/ambient/inbox';
import { respond, settle } from '@/ambient/learn';
import { DEFAULTS, type Preferences } from '@/ambient/preferences';
import { deliveryReason } from '@/ambient/reason';
import type { AmbientStore } from '@/ambient/store';

// Wednesday 25 January 2023, 15:00 local: the next Digest is at 18:00.
const NOW = new Date(2023, 0, 25, 15, 0);

function update(
  id: string,
  urgency: number,
  eventClass: 'earnings' | 'material' = 'earnings'
): Update {
  return {
    update_id: id,
    kind: 'release',
    at: NOW.toISOString(),
    relation: 'holding',
    via: null,
    role: null,
    urgency: { kind: 'baseline', value: urgency, exposure: urgency, hours_to_session: 0 },
    event: {
      event_id: `event-${id}`,
      company: { cik: 1, symbol: 'NVDA', name: 'NVIDIA CORP' },
      event_class: eventClass,
      material_kinds: eventClass === 'material' ? ['officer_change'] : [],
      event_date: '2023-01-25',
      day0: '2023-01-25',
      window_end: '2023-01-25',
      first_accepted_at: NOW.toISOString(),
      disclosures: [],
    },
  };
}

/** The store's operations over arrays, as the SQLite store keeps them. */
function memoryStore() {
  const decisions: Decision[] = [];
  const responses: Response[] = [];
  const bandits: Record<string, ReturnType<AmbientStore['bandit']>> = {};
  const store = {
    hasDecision: (id: string) => decisions.some((decision) => decision.updateId === id),
    addDecision: (decision: Decision) =>
      !decisions.some((other) => other.updateId === decision.updateId) &&
      decisions.push(decision) > 0,
    decisions: (since: string) =>
      decisions.filter((decision) => decision.decidedAt >= since).reverse(),
    decisionsOf: (eventId: string) => decisions.filter((decision) => decision.eventId === eventId),
    unsettled: () => decisions.filter((decision) => decision.reward === null),
    settle(updateId: string, reward: number, at: string) {
      const index = decisions.findIndex((decision) => decision.updateId === updateId);
      decisions[index] = { ...decisions[index], reward, settledAt: at };
    },
    forgetReplayed(moment: string) {
      const forgotten = decisions.filter(
        (decision) => decision.replay && Date.parse(decision.updateAt) > Date.parse(moment)
      );
      for (const decision of forgotten) decisions.splice(decisions.indexOf(decision), 1);
      return forgotten;
    },
    addResponse: (response: Response) => void responses.push(response),
    responses: (ids: string[]) => responses.filter((response) => ids.includes(response.updateId)),
    bandit: (replay: boolean) => bandits[String(replay)] ?? null,
    saveBandit: (replay: boolean, bandit: NonNullable<ReturnType<AmbientStore['bandit']>>) => {
      bandits[String(replay)] = bandit;
    },
  };
  return { store, decisions, responses, bandits };
}

function delivery(
  store: ReturnType<typeof memoryStore>['store'],
  preferences: Partial<Preferences> = {},
  context: Partial<Context> = {}
) {
  const notified: string[] = [];
  const digests: { titles: string[]; at: Date }[] = [];
  const settings: Delivery = {
    now: NOW,
    moment: '2023-01-25T20:00:00Z',
    replay: false,
    trigger: 'push',
    preferences: { ...DEFAULTS, ...preferences },
    mayNotify: true,
    random: seeded(11),
    sense: async () => ({
      ...unsensed(NOW, false),
      place: 'home',
      motion: 'stationary',
      ...context,
    }),
    store,
    notify: async (item) => void notified.push(item.update_id),
    scheduleDigest: async (items, at) =>
      void digests.push({ titles: items.map((item) => item.title), at }),
  };
  return { settings, notified, digests };
}

test('an urgent update always notifies, and the rules weigh the rest against the context', async () => {
  const { store } = memoryStore();
  const { settings, notified, digests } = delivery(store, { exploration: 0 }, { busy: true });

  const decisions = await deliver(
    [update('urgent', 0.6), update('middling', 0.2), update('minor', 0.01)],
    settings
  );

  expect(
    decisions.map((decision) => [decision.updateId, decision.mode, decision.propensity])
  ).toEqual([
    ['urgent', 'notify', 1],
    // Busy in a meeting, the user is not receptive, so a middling update waits for the Digest.
    ['middling', 'digest', 1],
    ['minor', 'widget', 1],
  ]);
  expect(notified).toEqual(['urgent']);
  expect(digests).toEqual([{ titles: ['NVIDIA: Results'], at: new Date(2023, 0, 25, 18, 0) }]);
  expect(decisions[1].deliveredAt).toBe(new Date(2023, 0, 25, 18, 0).toISOString());
  expect(decisions[1].context.busy).toBe(true);
  // Each decision records what made the app check and when its filing was accepted.
  expect(decisions[0].trigger).toBe('push');
  expect(decisions[0].updateAt).toBe(NOW.toISOString());
});

test('with exploration, every mode keeps a chance, and the logged propensity is the one used', async () => {
  const { store } = memoryStore();
  const { settings } = delivery(store, { exploration: 0.3 });
  const updates = Array.from({ length: 60 }, (_, i) => update(String(i), 0.2));

  const decisions = await deliver(updates, settings);

  const modes = new Set(decisions.map((decision) => decision.mode));
  expect(modes).toEqual(new Set(['notify', 'digest', 'widget']));
  for (const decision of decisions) {
    expect(decision.propensity).toBe(decision.probabilities[decision.mode]);
    expect(decision.probabilities.widget).toBeCloseTo(0.1);
  }
});

test('an update is decided once, however often it is fetched', async () => {
  const { store, decisions } = memoryStore();
  const { settings, notified } = delivery(store, { policy: 'always' });

  await deliver([update('a', 0.01)], settings);
  await deliver([update('a', 0.01)], settings);

  expect(decisions).toHaveLength(1);
  expect(notified).toEqual(['a']);
});

test('opening an Event settles its updates and teaches the learned policy', async () => {
  const memory = memoryStore();
  const { settings } = delivery(memory.store, { exploration: 0 });
  await deliver([update('a', 0.01), update('b', 0.01)], settings);
  expect(waiting(inbox(memory.store, NOW, false)).map((decision) => decision.updateId)).toEqual([
    'b',
    'a',
  ]);

  respond(memory.store, 'event-a', 'opened', 'widget', new Date(NOW.getTime() + 60_000));

  expect(memory.decisions.map((decision) => decision.reward)).toEqual([1, null]);
  expect(memory.bandits.false?.observations).toBe(1);
  expect(waiting(inbox(memory.store, NOW, false)).map((decision) => decision.updateId)).toEqual([
    'b',
  ]);
  // Two hours on, the other one settles unopened.
  expect(settle(memory.store, new Date(NOW.getTime() + 3 * 3_600_000))).toBe(1);
  expect(memory.decisions[1].reward).toBe(0);
});

test('an update reads as its company and Event', () => {
  expect(updateTitle(update('a', 0.1, 'material'))).toBe('NVIDIA: Change of CEO or CFO');
});

test('two checks delivering the same update at once notify it once', async () => {
  const { store, decisions } = memoryStore();
  const { settings, notified } = delivery(store, { policy: 'always' });

  await Promise.all([deliver([update('a', 0.6)], settings), deliver([update('a', 0.6)], settings)]);

  expect(decisions).toHaveLength(1);
  expect(notified).toEqual(['a']);
});

test('a replay that begins again delivers its updates again, and live decisions stay', async () => {
  const { store, decisions } = memoryStore();
  const { settings, notified, digests } = delivery(store, { exploration: 0 }, { busy: true });
  const replayed: Delivery = { ...settings, replay: true };
  const from = new Date(NOW.getTime() - 60_000).toISOString();
  await deliver([update('live', 0.2)], settings);
  await deliver([update('urgent', 0.6), update('middling', 0.2)], replayed);

  await forgetReplayed(from, { ...replayed, store });

  expect(decisions.map((decision) => decision.updateId)).toEqual(['live']);
  // The Digest still to come no longer lists what the replay will bring again.
  expect(digests.at(-1)!.titles).toHaveLength(1);

  await deliver([update('urgent', 0.6), update('middling', 0.2)], replayed);

  expect(notified).toEqual(['urgent', 'urgent']);
  expect(digests.at(-1)!.titles).toHaveLength(2);
  expect(inbox(store, NOW, true).map((item) => item.decision.updateId)).toEqual([
    'middling',
    'urgent',
  ]);
  expect(inbox(store, NOW, false).map((item) => item.decision.updateId)).toEqual(['live']);
});

test('a replay that begins later keeps what was decided before its moment', async () => {
  const { store, decisions } = memoryStore();
  const { settings, digests } = delivery(store, { exploration: 0 });
  await deliver([update('urgent', 0.6)], { ...settings, replay: true });

  await forgetReplayed(NOW.toISOString(), { ...settings, store });

  expect(decisions).toHaveLength(1);
  expect(digests).toEqual([]);
});

test('without the permission to notify, every update goes to the widget and says why', async () => {
  const { store, decisions } = memoryStore();
  const { settings, notified, digests } = delivery(store);

  await deliver([update('urgent', 0.9), update('middling', 0.1)], {
    ...settings,
    mayNotify: false,
  });

  expect(decisions.map(({ mode, propensity, muted }) => [mode, propensity, muted])).toEqual([
    ['widget', 1, true],
    ['widget', 1, true],
  ]);
  expect(deliveryReason(decisions[0])).toMatch(/notifications are off for this app/);
  expect([notified, digests]).toEqual([[], []]);
  expect(waiting(inbox(store, NOW, false))[0].updateId).toBe('urgent');
});
