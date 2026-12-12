import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  MATERIAL_KIND_NAMES,
  RELATION_NAMES,
  companySymbol,
  displayName,
  eventName,
  findRange,
  formatDate,
  formatDaysUntil,
  formatShortDate,
  formatWeekday,
  formatWeight,
  formatMoneyRange,
  formatRange,
  formatReturn,
  horizonName,
  rangeName,
  type Range,
} from './format.ts';

const baseline: Range = {
  kind: 'baseline',
  horizon_days: 1,
  coverage: 0.8,
  lower: -0.0163,
  upper: 0.0163,
  expected: null,
};

test('returns carry their sign', () => {
  assert.equal(formatReturn(0.0163), '+1.6%');
  assert.equal(formatReturn(-0.02), '-2.0%');
  assert.equal(formatReturn(0), '0.0%');
});

test('symmetric ranges read as plus or minus', () => {
  assert.equal(formatRange(baseline), '±1.6%');
  assert.equal(formatMoneyRange(baseline, 10_000), '±$163');
});

test('asymmetric ranges read from downside to upside', () => {
  const impact: Range = {
    ...baseline,
    kind: 'impact',
    lower: -0.012,
    upper: 0.02,
    expected: 0.004,
  };
  assert.equal(formatRange(impact), '-1.2% to +2.0%');
  assert.equal(formatMoneyRange(impact, 1000), '-$12 to +$20');
});

test('ranges are named by kind and coverage', () => {
  assert.equal(rangeName(baseline), '80% Baseline range');
  assert.equal(rangeName({ ...baseline, kind: 'impact' }), '80% Impact range');
  assert.equal(rangeName({ ...baseline, kind: 'impact', coverage: 0.95 }), '95% stress range');
  assert.equal(horizonName(1), 'next trading day');
  assert.equal(horizonName(5), 'next 5 trading days');
  assert.equal(findRange([baseline], 1, 0.8), baseline);
  assert.equal(findRange([baseline], 5, 0.8), undefined);
});

test('events are named by class and kind', () => {
  assert.equal(eventName({ event_class: 'earnings', material_kinds: [] }), 'Earnings Event');
  assert.equal(
    eventName({ event_class: 'material', material_kinds: ['bankruptcy'] }),
    'Material Event: Bankruptcy'
  );
});

test('dates are calendar dates, whatever the time zone', () => {
  assert.equal(formatDate('2026-12-14'), 'Mon, Dec 14, 2026');
  assert.equal(formatShortDate('2026-12-14'), 'Dec 14');
  assert.equal(formatWeekday('2026-12-14'), 'Mon');
});

test('a date reads as days from the moment shown', () => {
  assert.equal(formatDaysUntil('2022-05-25', '2022-05-03T12:00:00Z'), 'in 22 days');
  assert.equal(formatDaysUntil('2022-05-04', '2022-05-03T23:30:00Z'), 'tomorrow');
  assert.equal(formatDaysUntil('2022-05-03', '2022-05-03T08:00:00Z'), 'today');
});

test('weights are whole percentages', () => {
  assert.equal(formatWeight(0.234), '23%');
});

test('companies show what is known of them', () => {
  assert.equal(companySymbol({ cik: 1, symbol: 'AAPL', name: 'Apple Inc.' }), 'AAPL');
  assert.equal(companySymbol({ cik: 1, symbol: null, name: null }), 'CIK 1');
  assert.equal(displayName({ cik: 1, symbol: null, name: null }), 'CIK 1');
});

test('names drop the state SEC adds to tell filers apart', () => {
  assert.equal(displayName({ cik: 1, symbol: 'DIOD', name: 'DIODES INC /DEL/' }), 'DIODES INC');
  assert.equal(displayName({ cik: 1, symbol: 'NVDA', name: 'NVIDIA CORP/CA' }), 'NVIDIA CORP');
  assert.equal(displayName({ cik: 1, symbol: 'T', name: 'AT&T INC.' }), 'AT&T INC.');
  assert.equal(displayName({ cik: 1, symbol: 'X', name: null }), 'X');
});

test('display names never speak of trading advice', () => {
  const names = [
    ...Object.values(MATERIAL_KIND_NAMES),
    ...Object.values(RELATION_NAMES),
    rangeName(baseline),
    rangeName({ ...baseline, kind: 'impact' }),
  ];
  for (const name of names) {
    assert.doesNotMatch(name, /\b(buy|sell|price target|signal|opportunity)\b/i);
  }
});
