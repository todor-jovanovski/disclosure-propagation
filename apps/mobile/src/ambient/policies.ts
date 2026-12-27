// The delivery policies (spec 16.2): each weighs an update's Urgency against the user's
// Interruptibility and gives a probability to each Delivery mode. The app samples the mode it uses
// and logs its probability, so that any policy can be compared offline on the same log.

/** How an update reaches the user: a notification now, the next Digest, or only the widget. */
export type Mode = 'notify' | 'digest' | 'widget';
export const MODES: readonly Mode[] = ['notify', 'digest', 'widget'];

/** The policy that chooses the Delivery mode: always notify, the rules, or the learned one. */
export type PolicyName = 'always' | 'rules' | 'learned';

export type Probabilities = Record<Mode, number>;

// Urgency thresholds, on the Baseline Urgency's scale: the share of the portfolio's 1-day range a
// company can move, discounted by the wait for the market.
/** An update this urgent always notifies: no policy may delay it, and none explores with it. */
export const URGENT = 0.5;
/** An update this urgent notifies when the user is receptive. */
const NOTIFY = 0.15;
export const RECEPTIVE = 0.5;
/** Below this, an update shows only on the widget. */
const DIGEST = 0.03;

export function certain(mode: Mode): Probabilities {
  return { notify: 0, digest: 0, widget: 0, [mode]: 1 };
}

/** The rule policy's mode for an update's Urgency and the user's Interruptibility. */
export function ruleMode(urgency: number, interruptibility: number): Mode {
  if (urgency >= URGENT) return 'notify';
  if (urgency >= NOTIFY && interruptibility >= RECEPTIVE) return 'notify';
  return urgency >= DIGEST ? 'digest' : 'widget';
}

/** A policy's probabilities with a share `epsilon` spread over every mode, so that each has a
 * chance in the log; an urgent update always notifies. */
export function explore(chosen: Probabilities, urgency: number, epsilon: number): Probabilities {
  if (urgency >= URGENT) return certain('notify');
  const spread = epsilon / MODES.length;
  return {
    notify: (1 - epsilon) * chosen.notify + spread,
    digest: (1 - epsilon) * chosen.digest + spread,
    widget: (1 - epsilon) * chosen.widget + spread,
  };
}

/** The mode a uniform draw in [0, 1) picks from the probabilities. */
export function draw(probabilities: Probabilities, uniform: number): Mode {
  let cumulative = 0;
  for (const mode of MODES) {
    cumulative += probabilities[mode];
    if (uniform < cumulative) return mode;
  }
  return MODES.findLast((mode) => probabilities[mode] > 0) ?? 'notify';
}
