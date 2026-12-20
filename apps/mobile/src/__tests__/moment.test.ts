import { momentText, parseMoment, replayMoment } from '@/settings/moment';

test('a typed local time becomes a moment and back', () => {
  const moment = parseMoment('2022-05-02 08:00');

  expect(moment).not.toBeNull();
  expect(momentText(moment!)).toBe('2022-05-02 08:00');
  expect(parseMoment('2022-05-02')).toBe(new Date(2022, 4, 2).toISOString());
});

test('anything else is no moment', () => {
  expect(parseMoment('2022-02-30 08:00')).toBeNull();
  expect(parseMoment('yesterday')).toBeNull();
});

test('a running replay advances with the clock, to the minute', () => {
  const started = new Date('2024-12-14T10:00:00Z');
  const later = new Date('2024-12-14T11:30:45Z');

  expect(replayMoment('2023-01-25T13:00:00.000Z', null, later)).toBe('2023-01-25T13:00:00.000Z');
  expect(replayMoment('2023-01-25T13:00:00.000Z', started.toISOString(), later)).toBe(
    '2023-01-25T14:30:00.000Z'
  );
});
