import type { Context } from '@/ambient/context';
import type { Decision } from '@/ambient/decisions';
import { MODES, RECEPTIVE, URGENT } from '@/ambient/policies';

/** Why an update reached the user the way it did, in one sentence from what the policy read, so
 * that a delivery the user did not expect can be understood, and corrected in Settings. */
export function deliveryReason(decision: Decision): string {
  const { mode, probabilities, urgency, interruptibility, policy, context, muted } = decision;
  if (muted) return 'It showed only on the widget because notifications are off for this app.';
  if (urgency >= URGENT) return 'It notified you because it could move your portfolio a lot.';
  if (policy === 'always') return 'It notified you because Delivery is set to always notify.';
  const likeliest = MODES.reduce((best, one) =>
    probabilities[one] > probabilities[best] ? one : best
  );
  if (mode !== likeliest) {
    return `It came this way at random, as a few updates do so that delivery policies can be compared.`;
  }
  const state = userState(context);
  if (mode === 'notify') {
    return state.free
      ? `It notified you because ${state.words}.`
      : 'It notified you because you have found updates like it useful.';
  }
  if (mode === 'digest') {
    return interruptibility < RECEPTIVE && !state.free
      ? `It waited for the Digest because ${state.words}.`
      : 'It waited for the Digest because it was not urgent.';
  }
  return 'It showed only on the widget because it could hardly move your portfolio.';
}

/** The strongest thing the context says about whether the user could be interrupted. */
function userState(context: Context): { words: string; free: boolean } {
  if (context.foreground) return { words: 'you had the app open', free: true };
  if (context.quiet) return { words: 'it was within your quiet hours', free: false };
  if (context.motion === 'automotive') return { words: 'you were driving', free: false };
  if (context.motion === 'running' || context.motion === 'cycling') {
    return { words: 'you were exercising', free: false };
  }
  if (context.busy) return { words: 'your calendar had you busy', free: false };
  if (context.place === 'home') return { words: 'you were at home', free: true };
  if (context.place === 'work') return { words: 'you were at work', free: true };
  if (context.place === 'elsewhere') return { words: 'you were out', free: false };
  return { words: 'nothing showed you were busy', free: true };
}
