import { greedy, learn, newBandit, seeded, thompson } from '@/ambient/bandit';
import { unsensed, withinHours, type Context } from '@/ambient/context';
import { reward, type Decision, type Response } from '@/ambient/decisions';
import { digestContent, nextDigest } from '@/ambient/digest';
import { interruptibility } from '@/ambient/interruptibility';
import { draw, explore, ruleMode, URGENT, type Mode } from '@/ambient/policies';

const NOON = new Date(2023, 0, 25, 12, 0);

function context(overrides: Partial<Context>): Context {
  return { ...unsensed(NOON, false), place: 'home', motion: 'stationary', ...overrides };
}

test('the user is most receptive on the phone and least while driving, busy or in quiet hours', () => {
  const home = interruptibility(context({}));

  expect(interruptibility(context({ foreground: true, quiet: true }))).toBe(1);
  expect(interruptibility(context({ place: 'work' }))).toBeLessThan(home);
  expect(interruptibility(context({ minutesSinceUse: 2 }))).toBeGreaterThan(home);
  expect(interruptibility(context({ motion: 'automotive' }))).toBeLessThanOrEqual(0.1);
  expect(interruptibility(context({ busy: true }))).toBeLessThanOrEqual(0.2);
  expect(interruptibility(context({ quiet: true, minutesSinceUse: 1 }))).toBeLessThanOrEqual(0.05);
});

test('quiet hours may wrap past midnight', () => {
  expect(withinHours(23 * 60, '22:00', '07:00')).toBe(true);
  expect(withinHours(6 * 60, '22:00', '07:00')).toBe(true);
  expect(withinHours(12 * 60, '22:00', '07:00')).toBe(false);
  expect(withinHours(13 * 60, '12:30', '14:00')).toBe(true);
});

test('the rules notify an urgent update, or a fairly urgent one when the user is receptive', () => {
  expect(ruleMode(URGENT, 0)).toBe('notify');
  expect(ruleMode(0.2, 0.8)).toBe('notify');
  expect(ruleMode(0.2, 0.2)).toBe('digest');
  expect(ruleMode(0.01, 1)).toBe('widget');
});

test('exploration gives every mode a chance, except that an urgent update always notifies', () => {
  const explored = explore({ notify: 0, digest: 1, widget: 0 }, 0.1, 0.3);

  expect(explored.notify).toBeCloseTo(0.1);
  expect(explored.digest).toBeCloseTo(0.8);
  expect(explored.notify + explored.digest + explored.widget).toBeCloseTo(1);
  expect(explore({ notify: 0, digest: 1, widget: 0 }, URGENT, 0.3)).toEqual({
    notify: 1,
    digest: 0,
    widget: 0,
  });
  expect(draw(explored, 0.05)).toBe('notify');
  expect(draw(explored, 0.5)).toBe('digest');
  expect(draw(explored, 0.95)).toBe('widget');
});

test('the bandit learns which mode pays in which context', () => {
  // Two contexts as features: [bias, receptive]. Notifying pays when the user is receptive and
  // costs otherwise; the Digest pays a little in both.
  const random = seeded(7);
  let bandit = newBandit(2);
  const payoff = (mode: Mode, receptive: number) =>
    mode === 'notify' ? (receptive ? 1 : -0.5) : mode === 'digest' ? 0.3 : 0;
  for (let round = 0; round < 300; round += 1) {
    const receptive = round % 2;
    const mode = (['notify', 'digest', 'widget'] as const)[round % 3];
    bandit = learn(bandit, mode, [1, receptive], payoff(mode, receptive));
  }

  expect(greedy(bandit, [1, 1])).toBe('notify');
  expect(greedy(bandit, [1, 0])).toBe('digest');
  const probabilities = thompson(bandit, [1, 1], random);
  expect(probabilities.notify).toBeGreaterThan(0.9);
  expect(probabilities.notify + probabilities.digest + probabilities.widget).toBeCloseTo(1);
  // Before any observation, Thompson sampling spreads its choices.
  expect(thompson(newBandit(2), [1, 1], seeded(1)).widget).toBeGreaterThan(0.2);
});

function decision(overrides: Partial<Decision>): Decision {
  return {
    updateId: 'a',
    eventId: 'a',
    updateAt: '2023-01-25T11:58:00Z',
    title: 'NVDA: Earnings Event',
    decidedAt: '2023-01-25T12:00:00Z',
    moment: '2023-01-25T12:00:00Z',
    replay: false,
    trigger: 'push',
    policy: 'rules',
    mode: 'notify',
    propensity: 0.9,
    probabilities: { notify: 0.9, digest: 0.05, widget: 0.05 },
    urgency: 0.2,
    interruptibility: 0.7,
    context: context({}),
    features: [1],
    deliveredAt: '2023-01-25T12:00:00Z',
    reward: null,
    settledAt: null,
    ...overrides,
  };
}

const at = (minutes: number) => new Date(Date.parse('2023-01-25T12:00:00Z') + minutes * 60_000);

function response(kind: Response['kind'], minutes: number): Response {
  return { updateId: 'a', at: at(minutes).toISOString(), kind, source: 'notification' };
}

test('a decision earns 1 when engaged with within two hours, and pays for an interruption', () => {
  expect(reward(decision({}), [response('opened', 30)], at(31))).toBe(1);
  expect(reward(decision({}), [], at(60))).toBeNull();
  expect(reward(decision({}), [], at(121))).toBe(0);
  expect(reward(decision({}), [response('opened', 150)], at(151))).toBe(0);
  expect(reward(decision({}), [response('dismissed', 1)], at(121))).toBe(-0.5);
  expect(reward(decision({}), [response('not_now', 1)], at(2))).toBe(-0.5);
  expect(reward(decision({}), [response('useful', 1)], at(2))).toBe(1);
});

test('the Digest comes at the next of its times and lists its first updates', () => {
  const morning = new Date(2023, 0, 25, 7, 0);
  const evening = new Date(2023, 0, 25, 19, 0);

  expect(nextDigest(morning, ['08:00', '18:00'])).toEqual(new Date(2023, 0, 25, 8, 0));
  expect(nextDigest(evening, ['08:00', '18:00'])).toEqual(new Date(2023, 0, 26, 8, 0));
  expect(digestContent(['A', 'B', 'C', 'D', 'E'])).toEqual({
    title: 'Digest: 5 updates',
    body: 'A, B, C, and 2 more.',
  });
});
