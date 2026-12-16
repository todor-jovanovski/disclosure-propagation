import type { components } from '@disprop/shared';

import type { Context } from '@/ambient/context';

export type Update = components['schemas']['Update'];

/** What the learned policy reads of an update and the context, in this order. Few, because one
 * user's earnings season gives a few hundred decisions to learn from. */
export const FEATURES = [
  'bias',
  'urgency',
  'interruptibility',
  'holding',
  'earnings',
  'moving',
  'busy',
  'quiet',
  'foreground',
  'market_open',
] as const;

export type Features = number[];

export function features(update: Update, context: Context, interruptibility: number): Features {
  const moving = context.motion !== 'stationary' && context.motion !== 'unknown';
  return [
    1,
    // Urgency spans orders of magnitude; its square root keeps the large ones from dominating.
    Math.sqrt(Math.max(update.urgency.value, 0)),
    interruptibility,
    update.relation === 'holding' ? 1 : 0,
    update.event.event_class === 'earnings' ? 1 : 0,
    moving ? 1 : 0,
    context.busy ? 1 : 0,
    context.quiet ? 1 : 0,
    context.foreground ? 1 : 0,
    update.urgency.hours_to_session === 0 ? 1 : 0,
  ];
}
