import { unsensed } from '@/ambient/context';
import type { Decision } from '@/ambient/decisions';
import { deliveryReason } from '@/ambient/reason';

const calm = unsensed(new Date('2022-05-25T20:00:00Z'), false);
const decision: Decision = {
  updateId: 'u',
  eventId: 'e',
  updateAt: '2022-05-25T20:22:00Z',
  title: 'NVDA: Results',
  decidedAt: '2022-05-25T20:23:00Z',
  moment: '2022-05-25T20:23:00Z',
  replay: true,
  trigger: 'clock',
  policy: 'rules',
  mode: 'notify',
  propensity: 0.93,
  probabilities: { notify: 0.94, digest: 0.03, widget: 0.03 },
  urgency: 0.23,
  interruptibility: 0.5,
  context: calm,
  features: [],
  deliveredAt: '2022-05-25T20:23:00Z',
  reward: null,
  settledAt: null,
};
const digest = { notify: 0.03, digest: 0.94, widget: 0.03 };

test('a delivery is explained by what decided it', () => {
  expect(deliveryReason({ ...decision, urgency: 0.6 })).toMatch(/could move your portfolio a lot/);
  expect(deliveryReason({ ...decision, policy: 'always' })).toMatch(/set to always notify/);
  expect(
    deliveryReason({ ...decision, context: { ...calm, foreground: true }, interruptibility: 1 })
  ).toBe('It notified you because you had the app open.');
  expect(
    deliveryReason({
      ...decision,
      mode: 'digest',
      probabilities: digest,
      interruptibility: 0.1,
      context: { ...calm, motion: 'automotive' },
    })
  ).toBe('It waited for the Digest because you were driving.');
  expect(deliveryReason({ ...decision, mode: 'digest', probabilities: digest })).toBe(
    'It waited for the Digest because it was not urgent.'
  );
});

test('an exploring delivery says it was drawn at random', () => {
  expect(deliveryReason({ ...decision, mode: 'widget' })).toMatch(/at random/);
});

test('a learned notification does not claim the user was free when they were not', () => {
  const reason = deliveryReason({
    ...decision,
    policy: 'learned',
    context: { ...calm, quiet: true },
    interruptibility: 0.05,
  });
  expect(reason).toMatch(/found updates like it useful/);
});
