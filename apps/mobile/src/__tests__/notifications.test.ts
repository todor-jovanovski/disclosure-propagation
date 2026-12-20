import type { Decision } from '@/ambient/decisions';
import type { Update } from '@/ambient/deliver';
import { notificationContent, scheduleDigest } from '@/updates/notifications';

// The notifications scheduled, by identifier, as the native module keeps them.
const mockScheduled = new Map<string, { content: { body: string } }>();

// The module sets how notifications show when it loads, which needs the native module.
jest.mock('expo-notifications', () => ({
  setNotificationHandler: jest.fn(),
  SchedulableTriggerInputTypes: { DATE: 'date' },
  cancelScheduledNotificationAsync: async (identifier: string) => {
    mockScheduled.delete(identifier);
  },
  scheduleNotificationAsync: async (request: { identifier: string; content: { body: string } }) => {
    mockScheduled.set(request.identifier, request);
  },
}));

function update(urgency: number): Update {
  const at = '2026-12-16T21:05:00Z';
  return {
    update_id: 'a',
    kind: 'release',
    at,
    relation: 'holding',
    via: null,
    role: null,
    urgency: { kind: 'baseline', value: urgency, exposure: urgency, hours_to_session: 0 },
    event: {
      event_id: 'a',
      company: { cik: 1045810, symbol: 'NVDA', name: 'NVIDIA CORP' },
      event_class: 'earnings',
      material_kinds: [],
      event_date: '2026-12-16',
      day0: '2026-12-17',
      window_end: '2026-12-17',
      first_accepted_at: at,
      disclosures: [],
    },
  };
}

test('a Digest at another time leaves the one pending at its own time in place', async () => {
  // As after the user changes the Digest's times: an update joins a Digest at the new time while
  // another waits for the Digest at the old one.
  const titled = (title: string) => ({ title }) as Decision;
  await scheduleDigest([titled('MSFT: Earnings Event')], new Date('2026-12-18T17:00:00Z'));
  await scheduleDigest([titled('AAPL: Earnings Event')], new Date('2026-12-18T11:34:00Z'));
  await scheduleDigest(
    [titled('AAPL: Earnings Event'), titled('AMD: Earnings Event')],
    new Date('2026-12-18T11:34:00Z')
  );
  expect([...mockScheduled.values()].map((request) => request.content.body).sort()).toEqual([
    'AAPL: Earnings Event, AMD: Earnings Event.',
    'MSFT: Earnings Event.',
  ]);
});

test('an urgent update notifies through a Focus, and the others wait as the Focus decides', () => {
  expect(notificationContent(update(0.5)).interruptionLevel).toBe('timeSensitive');
  expect(notificationContent(update(0.49)).interruptionLevel).toBe('active');
  expect(notificationContent(update(0.6))).toMatchObject({
    title: 'NVDA: Earnings Event',
    data: { eventId: 'a', updateId: 'a' },
  });
});
