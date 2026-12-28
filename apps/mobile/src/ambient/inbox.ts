import type { Decision, Response } from '@/ambient/decisions';
import type { AmbientStore } from '@/ambient/store';

// The updates the app has delivered, as the Updates screen and the widget show them.

const KEPT_DAYS = 7;

export type InboxItem = {
  decision: Decision;
  /** Delivered by now: a Digest update is delivered at its Digest. */
  delivered: boolean;
  opened: boolean;
};

/** The past week's delivery decisions, of live use or of replays, latest first, with whether each
 * was delivered and opened. */
export function inbox(
  store: Pick<AmbientStore, 'decisions' | 'responses'>,
  now: Date,
  replay: boolean
): InboxItem[] {
  const since = new Date(now.getTime() - KEPT_DAYS * 86_400_000).toISOString();
  const decisions = store.decisions(since).filter((decision) => decision.replay === replay);
  const engaged = new Set(
    store
      .responses(decisions.map((decision) => decision.updateId))
      .filter((response: Response) => response.kind === 'opened' || response.kind === 'useful')
      .map((response) => response.updateId)
  );
  return decisions.map((decision) => ({
    decision,
    delivered: Date.parse(decision.deliveredAt) <= now.getTime(),
    opened: engaged.has(decision.updateId),
  }));
}

/** The delivered updates the user has not opened that did not notify, most urgent first: what
 * waits on the widget and in the Digest. */
export function waiting(items: InboxItem[]): Decision[] {
  return items
    .filter((item) => item.delivered && !item.opened && item.decision.mode !== 'notify')
    .map((item) => item.decision)
    .sort((a, b) => b.urgency - a.urgency);
}
