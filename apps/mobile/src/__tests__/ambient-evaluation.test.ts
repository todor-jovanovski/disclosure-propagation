import { seeded } from '@/ambient/bandit';
import { unsensed } from '@/ambient/context';
import type { Decision } from '@/ambient/decisions';
import {
  always,
  behavior,
  doublyRobust,
  interruptionsPerDay,
  ips,
  rules,
  snips,
  train,
} from '@/ambient/evaluation';
import { draw, MODES, type Mode } from '@/ambient/policies';

// A logged study: updates of low Urgency, modes drawn uniformly, and rewards that pay notifying
// a receptive user and the Digest otherwise.
const TRUE_REWARD: Record<Mode, [number, number]> = {
  notify: [-0.5, 1],
  digest: [0.4, 0.2],
  widget: [0, 0],
};

function log(count: number): Decision[] {
  const random = seeded(3);
  return Array.from({ length: count }, (_, i) => {
    const receptive = i % 2;
    const mode = draw({ notify: 1 / 3, digest: 1 / 3, widget: 1 / 3 }, random());
    const at = new Date(Date.UTC(2023, 0, 20) + i * 3_600_000).toISOString();
    return {
      updateId: String(i),
      eventId: String(i),
      updateAt: new Date(Date.parse(at) - (i % 3) * 600_000).toISOString(),
      title: 'X',
      decidedAt: at,
      moment: at,
      replay: false,
      trigger: i % 4 === 0 ? 'foreground' : 'push',
      policy: 'rules',
      mode,
      propensity: 1 / 3,
      probabilities: { notify: 1 / 3, digest: 1 / 3, widget: 1 / 3 },
      urgency: 0.2,
      interruptibility: receptive ? 0.9 : 0.1,
      context: unsensed(new Date(at), false),
      features: [1, receptive],
      deliveredAt: at,
      reward: TRUE_REWARD[mode][receptive],
      settledAt: at,
    };
  });
}

test('the estimators recover a policy value from uniformly logged decisions', () => {
  const decisions = log(3000);
  // The rules notify the receptive user and send the other to the Digest: (1 + 0.4) / 2.
  const truth = 0.7;

  expect(ips(decisions, rules)).toBeCloseTo(truth, 1);
  expect(snips(decisions, rules)).toBeCloseTo(truth, 1);
  expect(doublyRobust(decisions, rules, train(decisions))).toBeCloseTo(truth, 1);
  expect(snips(decisions, always)).toBeCloseTo(0.25, 1);
});

test('the behavior measures count modes, responses and interruptions', () => {
  const decisions = log(48);
  const notified = decisions.filter((decision) => decision.mode === 'notify');

  const measured = behavior(decisions, [
    { updateId: notified[0].updateId, at: notified[0].deliveredAt, kind: 'opened', source: 'app' },
  ]);

  expect(measured.decisions).toBe(48);
  expect(MODES.reduce((sum, mode) => sum + measured.byMode[mode], 0)).toBe(48);
  expect(measured.minutesToOpen).toBe(0);
  expect(measured.interruptionsPerDay).toBeCloseTo(notified.length / (47 / 24));
  expect(interruptionsPerDay(decisions, always)).toBeCloseTo(48 / (47 / 24));
  // Filings came 0, 10 or 20 minutes before their decisions, a third each.
  expect(measured.minutesToDecision).toBe(10);
  expect(measured.byTrigger).toEqual({
    push: 36,
    background: 0,
    foreground: 12,
    clock: 0,
    manual: 0,
  });
});
