// Offline evaluation of delivery policies on the exported decision log (spec 16.2): how much reward
// each policy would have earned on the same decisions, estimated from the logged probabilities,
// and the behavior measures of the course document. Node runs this module directly for
// `pnpm --filter @disprop/mobile evaluate`, so it imports only by relative paths.
import { expected, learn, newBandit, type Bandit } from './bandit.ts';
import type { Decision, Response, Trigger } from './decisions.ts';
import { certain, MODES, ruleMode, URGENT, type Mode, type Probabilities } from './policies.ts';

/** A policy to evaluate: its probability of each mode for a logged decision. */
export type Target = (decision: Decision) => Probabilities;

export const always: Target = () => certain('notify');
export const rules: Target = (decision) =>
  certain(ruleMode(decision.urgency, decision.interruptibility));

/** The learned policy acting greedily on a bandit trained on `training`. */
export function learned(training: Decision[]): Target {
  const bandit = train(training);
  return (decision) => {
    const scores = expected(bandit, decision.features);
    const best = MODES.reduce((top, mode) => (scores[mode] > scores[top] ? mode : top));
    // The guardrail every policy keeps: an urgent update always notifies.
    return certain(decision.urgency >= URGENT ? 'notify' : best);
  };
}

export function train(decisions: Decision[]): Bandit {
  return settled(decisions).reduce(
    (bandit, decision) => learn(bandit, decision.mode, decision.features, decision.reward!),
    newBandit(decisions[0]?.features.length ?? 0)
  );
}

function settled(decisions: Decision[]): Decision[] {
  return decisions.filter((decision) => decision.reward !== null);
}

function weight(decision: Decision, target: Target): number {
  return target(decision)[decision.mode] / decision.propensity;
}

/** Inverse propensity scoring: the mean reward reweighted to the target policy. */
export function ips(decisions: Decision[], target: Target): number {
  const used = settled(decisions);
  return mean(used.map((decision) => weight(decision, target) * decision.reward!));
}

/** Self-normalized IPS, with less variance for a little bias (Swaminathan and Joachims 2015). */
export function snips(decisions: Decision[], target: Target): number {
  const used = settled(decisions);
  const weights = used.map((decision) => weight(decision, target));
  const total = weights.reduce((sum, value) => sum + value, 0);
  if (total === 0) return Number.NaN;
  return used.reduce((sum, decision, i) => sum + weights[i] * decision.reward!, 0) / total;
}

/** The doubly robust estimate (Dudík, Langford and Li 2011): a reward model's prediction for the
 * target's modes, corrected by the reweighted error on the mode taken. */
export function doublyRobust(decisions: Decision[], target: Target, model: Bandit): number {
  const used = settled(decisions);
  return mean(
    used.map((decision) => {
      const predicted = expected(model, decision.features);
      const probabilities = target(decision);
      const direct = MODES.reduce((sum, mode) => sum + probabilities[mode] * predicted[mode], 0);
      const error = decision.reward! - predicted[decision.mode];
      return direct + weight(decision, target) * error;
    })
  );
}

/** Notifications a policy would send per day over the log's span. */
export function interruptionsPerDay(decisions: Decision[], target: Target): number {
  const total = decisions.reduce((sum, decision) => sum + target(decision).notify, 0);
  return total / days(decisions);
}

export type Behavior = {
  decisions: number;
  /** The share of updates the user engaged with. */
  responseRate: number;
  /** The median minutes from delivery to opening, over the updates opened. */
  minutesToOpen: number | null;
  /** Updates of at least the notify threshold's Urgency that did not notify. */
  urgentDelayed: number;
  interruptionsPerDay: number;
  byMode: Record<Mode, number>;
  /** The median minutes from a filing's acceptance to the decision on its update, as of the
   * moment the app answered, which in a replay differs from the phone's clock. */
  minutesToDecision: number | null;
  /** What made the app check, for each decision: pushes make decision moments follow filings. */
  byTrigger: Record<Trigger, number>;
};

/** What the logged behavior was: the course document's measures. */
export function behavior(decisions: Decision[], responses: Response[]): Behavior {
  const opened = new Map<string, number>();
  for (const response of responses) {
    if (response.kind !== 'opened' && response.kind !== 'useful') continue;
    const at = Date.parse(response.at);
    opened.set(response.updateId, Math.min(opened.get(response.updateId) ?? at, at));
  }
  const waits = decisions
    .filter((decision) => opened.has(decision.updateId))
    .map((decision) => (opened.get(decision.updateId)! - Date.parse(decision.deliveredAt)) / 60_000)
    .map((minutes) => Math.max(minutes, 0))
    .sort((a, b) => a - b);
  const byMode = { notify: 0, digest: 0, widget: 0 };
  const byTrigger = { push: 0, background: 0, foreground: 0, clock: 0, manual: 0 };
  for (const decision of decisions) {
    byMode[decision.mode] += 1;
    byTrigger[decision.trigger] += 1;
  }
  const lags = decisions
    .map((decision) => (Date.parse(decision.moment) - Date.parse(decision.updateAt)) / 60_000)
    .map((minutes) => Math.max(minutes, 0))
    .sort((a, b) => a - b);
  return {
    decisions: decisions.length,
    responseRate: decisions.length
      ? decisions.filter((decision) => decision.reward !== null && decision.reward > 0).length /
        decisions.length
      : 0,
    minutesToOpen: median(waits),
    urgentDelayed: decisions.filter(
      (decision) => decision.mode !== 'notify' && ruleMode(decision.urgency, 1) === 'notify'
    ).length,
    interruptionsPerDay: byMode.notify / days(decisions),
    byMode,
    minutesToDecision: median(lags),
    byTrigger,
  };
}

function days(decisions: Decision[]): number {
  const times = decisions.map((decision) => Date.parse(decision.decidedAt));
  if (!times.length) return 1;
  return Math.max((Math.max(...times) - Math.min(...times)) / 86_400_000, 1);
}

/** The middle of sorted values, the upper one of an even count; null for none. */
function median(sorted: number[]): number | null {
  return sorted.length ? sorted[Math.floor(sorted.length / 2)] : null;
}

function mean(values: number[]): number {
  return values.length ? values.reduce((sum, value) => sum + value, 0) / values.length : Number.NaN;
}
