import { eventLabel, shortName } from '@disprop/shared';

import { newBandit, thompson, type Bandit } from '@/ambient/bandit';
import type { Context } from '@/ambient/context';
import type { Decision, Trigger } from '@/ambient/decisions';
import { nextDigest } from '@/ambient/digest';
import { FEATURES, features, type Update } from '@/ambient/features';
import { interruptibility } from '@/ambient/interruptibility';
import {
  certain,
  draw,
  explore,
  ruleMode,
  type PolicyName,
  type Probabilities,
} from '@/ambient/policies';
import type { Preferences } from '@/ambient/preferences';
import type { AmbientStore } from '@/ambient/store';

export type { Update };

// The delivery policy that every update passes through (spec 16.2): the Ambient Intelligence
// component senses the user's context, weighs each update's Urgency against the user's
// Interruptibility, and delivers it as a notification, in the next Digest, or only on the widget,
// logging what it decided and how likely it was to.

export type Delivery = {
  now: Date;
  /** The moment the API answered as of, and whether it is a replay of the past. */
  moment: string;
  replay: boolean;
  trigger: Trigger;
  preferences: Preferences;
  /** Whether the app has the permission to notify. */
  mayNotify: boolean;
  random: () => number;
  sense: () => Promise<Context>;
  store: Pick<AmbientStore, 'hasDecision' | 'addDecision' | 'decisions' | 'bandit'>;
  notify: (update: Update) => Promise<void>;
  /** Schedules the Digest at `at` with its decisions, most urgent first, replacing any before. */
  scheduleDigest: (decisions: Decision[], at: Date) => Promise<void>;
};

/** Decides how each new update reaches the user, oldest first, and delivers it. */
export async function deliver(updates: Update[], delivery: Delivery): Promise<Decision[]> {
  const { now, preferences, random, store } = delivery;
  const fresh = updates.filter((update) => !store.hasDecision(update.update_id));
  if (!fresh.length) return [];
  const context = await delivery.sense();
  const receptive = interruptibility(context);
  const bandit = loadBandit(store, delivery.replay);
  const digest = nextDigest(now, preferences.digestTimes);
  const decisions: Decision[] = [];
  for (const update of fresh) {
    const x = features(update, context, receptive);
    const probabilities = delivery.mayNotify
      ? policyProbabilities(
          preferences.policy,
          update.urgency.value,
          receptive,
          () => thompson(bandit, x, random),
          preferences.exploration
        )
      : // The Digest is a notification too, so only the widget is left.
        certain('widget');
    const mode = draw(probabilities, random());
    const decision: Decision = {
      updateId: update.update_id,
      eventId: update.event.event_id,
      updateAt: update.at,
      title: updateTitle(update),
      decidedAt: now.toISOString(),
      moment: delivery.moment,
      replay: delivery.replay,
      trigger: delivery.trigger,
      policy: preferences.policy,
      muted: !delivery.mayNotify,
      mode,
      propensity: probabilities[mode],
      probabilities,
      urgency: update.urgency.value,
      interruptibility: receptive,
      context,
      features: x,
      deliveredAt: (mode === 'digest' ? digest : now).toISOString(),
      reward: null,
      settledAt: null,
    };
    // Another check may have decided the update meanwhile; it delivers it then.
    if (!store.addDecision(decision)) continue;
    if (mode === 'notify') await delivery.notify(update);
    decisions.push(decision);
  }
  if (decisions.some((decision) => decision.mode === 'digest')) {
    await delivery.scheduleDigest(digestOf(store, digest, now), digest);
  }
  return decisions;
}

/** What the Digest at `at` carries, most urgent first. */
function digestOf(store: Pick<AmbientStore, 'decisions'>, at: Date, now: Date): Decision[] {
  const since = new Date(now.getTime() - 2 * 86_400_000).toISOString();
  return store
    .decisions(since)
    .filter((decision) => decision.mode === 'digest' && decision.deliveredAt === at.toISOString())
    .sort((a, b) => b.urgency - a.urgency);
}

/** Forgets what earlier replays decided on updates filed after `moment`, so that a replay from
 * there delivers them again, and takes them out of the Digests still to come. */
export async function forgetReplayed(
  moment: string,
  {
    now,
    store,
    scheduleDigest,
  }: Pick<Delivery, 'now' | 'scheduleDigest'> & {
    store: Pick<AmbientStore, 'forgetReplayed' | 'decisions'>;
  }
): Promise<void> {
  const coming = store
    .forgetReplayed(moment)
    .filter(({ mode, deliveredAt }) => mode === 'digest' && Date.parse(deliveredAt) > now.getTime())
    .map((decision) => decision.deliveredAt);
  for (const time of new Set(coming)) {
    const at = new Date(time);
    await scheduleDigest(digestOf(store, at, now), at);
  }
}

/** A policy's probability of each Delivery mode; the rules and the learned policy explore. */
export function policyProbabilities(
  policy: PolicyName,
  urgency: number,
  receptive: number,
  learned: () => Probabilities,
  exploration: number
): Probabilities {
  if (policy === 'always') return certain('notify');
  const chosen = policy === 'rules' ? certain(ruleMode(urgency, receptive)) : learned();
  return explore(chosen, urgency, exploration);
}

/** The learned policy's state, or a fresh one when there is none or the features changed. */
export function loadBandit(store: Pick<AmbientStore, 'bandit'>, replay: boolean): Bandit {
  const saved = store.bandit(replay);
  return saved && saved.arms.notify.target.length === FEATURES.length
    ? saved
    : newBandit(FEATURES.length);
}

/** What an update says in a notification, the Digest and the widget: only the Event. */
export function updateTitle(update: Update): string {
  const { company } = update.event;
  return `${shortName(company)}: ${eventLabel(update.event)}`;
}
