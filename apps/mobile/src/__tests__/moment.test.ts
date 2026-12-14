import { momentText, parseMoment } from '@/settings/moment';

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
