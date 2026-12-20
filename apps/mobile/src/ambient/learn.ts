import { learn } from '@/ambient/bandit';
import { reward, type Response, type Source } from '@/ambient/decisions';
import { loadBandit } from '@/ambient/deliver';
import type { AmbientStore } from '@/ambient/store';

type Store = Pick<
  AmbientStore,
  'unsettled' | 'responses' | 'settle' | 'bandit' | 'saveBandit' | 'addResponse' | 'decisionsOf'
>;

/** Settles every decision whose reward is known by now and teaches the learned policy from it;
 * returns how many it settled. */
export function settle(store: Store, now: Date): number {
  const open = store.unsettled();
  const responses = store.responses(open.map((decision) => decision.updateId));
  const bandits = { live: loadBandit(store, false), replay: loadBandit(store, true) };
  let settled = 0;
  for (const decision of open) {
    const earned = reward(decision, responses, now);
    if (earned === null) continue;
    store.settle(decision.updateId, earned, now.toISOString());
    const key = decision.replay ? 'replay' : 'live';
    bandits[key] = learn(bandits[key], decision.mode, decision.features, earned);
    settled += 1;
  }
  if (settled) {
    store.saveBandit(false, bandits.live);
    store.saveBandit(true, bandits.replay);
  }
  return settled;
}

/** Records a response to the updates of an Event and settles what it decides. */
export function respond(
  store: Store,
  eventId: string,
  kind: Response['kind'],
  source: Source,
  now: Date
): void {
  const decisions = store.decisionsOf(eventId);
  if (!decisions.length) return;
  for (const decision of decisions) {
    store.addResponse({ updateId: decision.updateId, at: now.toISOString(), kind, source });
  }
  settle(store, now);
}
