import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  MATERIAL_KIND_NAMES,
  RELATION_NAMES,
  companyName,
  eventName,
  findRange,
  formatDate,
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
});

test('companies show what is known of them', () => {
  assert.equal(companyName({ cik: 1, symbol: 'AAPL', name: 'Apple Inc.' }), 'AAPL · Apple Inc.');
  assert.equal(companyName({ cik: 1, symbol: null, name: null }), 'CIK 1');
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
