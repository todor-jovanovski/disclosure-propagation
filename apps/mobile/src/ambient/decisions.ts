import type { Context } from '@/ambient/context';
import type { Mode, PolicyName, Probabilities } from '@/ambient/policies';

// The decision log (spec 16.2): every delivery decision with what the policy read and how likely
// it was to choose what it did, and every response of the user's to an update. It stays on the
// device; the user exports it for the evaluation.

/** What made the app check for updates: a push from the live pipeline, the system's background
 * check, the user opening the app, a running replay's clock, or the user asking in Settings. */
export type Trigger = 'push' | 'background' | 'foreground' | 'clock' | 'manual';

export type Decision = {
  updateId: string;
  eventId: string;
  /** When the update's filing was accepted, its Knowledge time. */
  updateAt: string;
  /** What the update said, such as "NVIDIA: Results", for the Digest and the widget. */
  title: string;
  /** When the policy decided, by the phone's clock, and the moment the app answered as of, which
   * differs from it in a replay. */
  decidedAt: string;
  moment: string;
  replay: boolean;
  /** What made the app check: decision moments that follow the user's own phone use would
   * sample the very context the policy learns about (ADR-0024). */
  trigger: Trigger;
  policy: PolicyName;
  /** Whether the app could not notify, for want of the permission, which left only the widget: the
   * evaluation leaves such a decision out. Absent from logs older than the field. */
  muted?: boolean;
  /** The mode used, its probability under the policy, and every mode's. */
  mode: Mode;
  propensity: number;
  probabilities: Probabilities;
  urgency: number;
  interruptibility: number;
  context: Context;
  features: number[];
  /** When the update reached the user: at once for a notification or the widget, at the next
   * Digest otherwise. */
  deliveredAt: string;
  /** The reward once settled (see `reward`), and when. */
  reward: number | null;
  settledAt: string | null;
};

export type ResponseKind = 'opened' | 'useful' | 'not_now' | 'dismissed';
export type Source = 'notification' | 'digest' | 'widget' | 'app';

export type Response = { updateId: string; at: string; kind: ResponseKind; source: Source };

/** How long after its delivery an update counts as engaged with when opened. */
export const WINDOW_MS = 2 * 60 * 60 * 1000;

// Rewards (D4): an update engaged with is worth 1 wherever it reached the user; a notification
// the user dismissed or put off costs half that, as an interruption without value; anything else
// is 0. The buttons on a notification say it directly.
const ENGAGED = 1;
const INTERRUPTION = -0.5;

/** A decision's reward from the responses to its update, or null while it can still change: until
 * the user engages, answers a notification's buttons, or the window after delivery passes. */
export function reward(decision: Decision, responses: Response[], now: Date): number | null {
  const own = responses.filter((response) => response.updateId === decision.updateId);
  const explicit = own.find(
    (response) => response.kind === 'useful' || response.kind === 'not_now'
  );
  if (explicit) return explicit.kind === 'useful' ? ENGAGED : INTERRUPTION;
  const closes = Date.parse(decision.deliveredAt) + WINDOW_MS;
  if (own.some((response) => response.kind === 'opened' && Date.parse(response.at) <= closes)) {
    return ENGAGED;
  }
  if (now.getTime() < closes) return null;
  return own.some((response) => response.kind === 'dismissed') ? INTERRUPTION : 0;
}
