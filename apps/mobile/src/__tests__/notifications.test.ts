import type { Update } from '@/ambient/deliver';
import { notificationContent } from '@/updates/notifications';

// The module sets how notifications show when it loads, which needs the native module.
jest.mock('expo-notifications', () => ({ setNotificationHandler: jest.fn() }));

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

test('an urgent update notifies through a Focus, and the others wait as the Focus decides', () => {
  expect(notificationContent(update(0.5)).interruptionLevel).toBe('timeSensitive');
  expect(notificationContent(update(0.49)).interruptionLevel).toBe('active');
  expect(notificationContent(update(0.6))).toMatchObject({
    title: 'NVDA: Earnings Event',
    data: { eventId: 'a', updateId: 'a' },
  });
});
