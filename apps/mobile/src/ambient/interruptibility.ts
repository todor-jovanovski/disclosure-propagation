import type { Context, Place } from '@/ambient/context';

// How receptive the user is to a notification now, from 0 to 1, by rules from the literature on
// interruptibility: people attend to notifications when they are already on the phone or just
// were, at home more than at work, and least while driving, exercising, in a meeting or asleep
// (Pejovic and Musolesi 2014; Mehrotra et al. 2016; Pielot et al. 2017). The learned policy reads
// the same context, so it can depart from these rules where the user's responses do.

const BY_PLACE: Record<Place, number> = {
  home: 0.7,
  work: 0.5,
  other: 0.5,
  elsewhere: 0.4,
  unknown: 0.5,
};
// Recent use of the app raises receptivity, and an event about to start lowers it.
const RECENT_USE_MINUTES = 10;
const RECENT_USE_BOOST = 0.2;
const EVENT_SOON_MINUTES = 5;
const EVENT_SOON_PENALTY = 0.2;
const WALKING_PENALTY = 0.1;
// Ceilings for states that rule a notification out whatever else holds.
const QUIET_CEILING = 0.05;
const DRIVING_CEILING = 0.1;
const EXERCISE_CEILING = 0.2;
const BUSY_CEILING = 0.2;

export function interruptibility(context: Context): number {
  if (context.foreground) return 1;
  let score = BY_PLACE[context.place];
  if (context.minutesSinceUse !== null && context.minutesSinceUse < RECENT_USE_MINUTES) {
    score += RECENT_USE_BOOST;
  }
  if (context.minutesToNextEvent !== null && context.minutesToNextEvent <= EVENT_SOON_MINUTES) {
    score -= EVENT_SOON_PENALTY;
  }
  if (context.motion === 'walking') score -= WALKING_PENALTY;
  const ceilings = [
    context.quiet ? QUIET_CEILING : 1,
    context.motion === 'automotive' ? DRIVING_CEILING : 1,
    context.motion === 'running' || context.motion === 'cycling' ? EXERCISE_CEILING : 1,
    context.busy ? BUSY_CEILING : 1,
  ];
  return Math.min(Math.max(score, 0), ...ceilings);
}
