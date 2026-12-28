import assert from 'node:assert/strict';
import { test } from 'node:test';

import {
  CHANNEL_NAMES,
  MATERIAL_KIND_NAMES,
  RELATION_NAMES,
  companySymbol,
  displayName,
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
  channelMove,
  formatFigure,
  formatGuidance,
  linkStrength,
  cardSentence,
  consensusText,
  coverageSentence,
  driverName,
  eventLabel,
  eventSentence,
  forecastHeld,
  forecastRange,
  namedDrivers,
  rangeSentence,
  releaseTiming,
  shortName,
  type Coverage,
  type Driver,
  type Forecast,
  type Guidance,
  type Link,
  type Range,
  type ShockStatement,
  type UpcomingEvent,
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

test('names read as they are written, not as SEC records them', () => {
  const names: [string, string | null, string, string][] = [
    ['DIOD', 'DIODES INC /DEL/', 'Diodes Inc', 'Diodes'],
    ['NVDA', 'NVIDIA CORP/CA', 'NVIDIA Corp', 'NVIDIA'],
    ['T', 'AT&T INC.', 'AT&T Inc.', 'AT&T'],
    ['AAPL', 'Apple Inc.', 'Apple Inc.', 'Apple'],
    ['AMZN', 'AMAZON COM INC', 'Amazon.com Inc', 'Amazon'],
    ['ASML', 'ASML HOLDING NV', 'ASML Holding NV', 'ASML Holding'],
    ['KLAC', 'KLA CORP', 'KLA Corp', 'KLA'],
    ['LRCX', 'LAM RESEARCH CORP', 'Lam Research Corp', 'Lam Research'],
    ['DE', 'DEERE & CO', 'Deere & Co', 'Deere & Co'],
    ['MRK', 'Merck & Co., Inc.', 'Merck & Co., Inc.', 'Merck & Co.'],
    ['CVS', 'CVS HEALTH Corp', 'CVS Health Corp', 'CVS Health'],
    ['BAC', 'BANK OF AMERICA CORP /DE/', 'Bank of America Corp', 'Bank of America'],
    ['USB', 'US BANCORP \\DE\\', 'US Bancorp', 'US Bancorp'],
    ['TM', 'TOYOTA MOTOR CORP/', 'Toyota Motor Corp', 'Toyota Motor'],
    ['MCK', 'MCKESSON CORP', 'McKesson Corp', 'McKesson'],
    ['FCX', 'FREEPORT-MCMORAN INC', 'Freeport-McMoran Inc', 'Freeport-McMoran'],
    ['MMM', '3M CO', '3M Co', '3M'],
    ['RIO', 'RIO TINTO PLC', 'Rio Tinto plc', 'Rio Tinto'],
    ['ETN', 'Eaton Corp plc', 'Eaton Corp plc', 'Eaton'],
    ['X', null, 'X', 'X'],
  ];
  for (const [symbol, name, shown, short] of names) {
    const company = { cik: 1, symbol, name };
    assert.equal(displayName(company), shown);
    assert.equal(shortName(company), short);
  }
  assert.equal(displayName({ cik: 7, symbol: null, name: null }), 'CIK 7');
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

const link = (overrides: Partial<Link>): Link => ({
  role: 'customer',
  company: null,
  name: 'Apple Inc.',
  since: '2021-02-04T21:00:00Z',
  flow: 'goods',
  revenue_share: null,
  supplier_dependency: 'mentioned',
  customer_dependency: 'not_applicable',
  specificity: 'unknown',
  prominence: 'not_applicable',
  weight: 0.3,
  evidence: [],
  ...overrides,
});

test('a link says how much it matters to the firm it is seen from', () => {
  assert.equal(linkStrength(link({ revenue_share: 0.59 })), '59% of revenue');
  assert.equal(
    linkStrength(link({ supplier_dependency: 'largest_customer' })),
    'Largest customer, buys goods'
  );
  assert.equal(
    linkStrength(
      link({ role: 'supplier', customer_dependency: 'sole_source', specificity: 'specific' })
    ),
    'Sole source of goods, made to order'
  );
  assert.equal(
    linkStrength(link({ role: 'competitor', flow: 'not_applicable', prominence: 'principal' })),
    'Principal competitor'
  );
});

test('figures keep the text the disclosure writes, with currency and scale', () => {
  assert.equal(formatFigure('1.25', 'units', 'USD'), '$1.25');
  assert.equal(formatFigure('(0.27)', 'units', 'USD'), '-$0.27');
  assert.equal(formatFigure('4,200', 'millions', 'USD'), '$4,200 million');
  assert.equal(formatFigure('5.30', 'units', 'TWD'), '5.30 TWD');
  const guidance = (overrides: Partial<Guidance>): Guidance => ({
    accession: 'a',
    item: 'revenue',
    label: 'Revenue',
    horizon: 'Q3 2022',
    horizon_end: null,
    status: 'given',
    low_text: '4,300',
    high_text: '4,500',
    low: 4.3e9,
    high: 4.5e9,
    scale: 'millions',
    currency: 'USD',
    percent: false,
    ...overrides,
  });
  assert.equal(formatGuidance(guidance({})), '$4,300 to $4,500 million');
  assert.equal(formatGuidance(guidance({ percent: true, low_text: '64', high_text: '64' })), '64%');
  assert.equal(formatGuidance(guidance({ status: 'withdrawn' })), 'Withdrawn');
});

test('a statement names its Channel and the way its quantity moves', () => {
  const statement = { channel: 'input_cost', quantity_direction: 'down' } as ShockStatement;
  assert.equal(channelMove(statement), 'Input cost ↓');
  assert.equal(
    channelMove({
      ...statement,
      channel: 'corporate_control',
      quantity_direction: 'not_applicable',
    }),
    'Corporate control'
  );
});

test('a range says what it means in one sentence', () => {
  assert.equal(
    rangeSentence('your portfolio', baseline, 10_000),
    'Four days in five, your portfolio moves less than $163 either way by the next close.'
  );
  assert.equal(
    rangeSentence('Alpha', { ...baseline, horizon_days: 5 }),
    'Four times in five, Alpha moves less than 1.6% either way over the next 5 trading days.'
  );
  const impact: Range = {
    ...baseline,
    kind: 'impact',
    lower: -0.012,
    upper: 0.02,
    expected: 0.004,
  };
  assert.equal(
    rangeSentence('your portfolio', impact, 1000),
    'Four days in five, your portfolio moves between -$12 and +$20 by the next close.'
  );
});

const forecast: Forecast = {
  moment: 'release',
  outcome: 'drift_5',
  made_at: '2022-07-27T21:05:00Z',
  session: '2022-07-28',
  resolves_at: '2022-08-04T21:00:00Z',
  expected: 0.01,
  lower_80: -0.02,
  upper_80: 0.04,
  lower_95: -0.05,
  upper_95: 0.07,
  drivers: [],
  realized: null,
  group_forecasts: 0,
  group_coverage: null,
  model: '2027-01-01',
};

test('a forecast reads as a range and says whether it held only once that is known', () => {
  assert.deepEqual(forecastRange(forecast), {
    kind: 'impact',
    horizon_days: 5,
    coverage: 0.8,
    lower: -0.02,
    upper: 0.04,
    expected: 0.01,
  });
  assert.equal(forecastRange(forecast, 0.95).upper, 0.07);
  assert.equal(forecastHeld(forecast), null);
  assert.equal(forecastHeld({ ...forecast, realized: 0.04 }), true);
  assert.equal(forecastHeld({ ...forecast, realized: -0.03 }), false);
});

test('drivers are named in words, and those with the same words are one', () => {
  assert.equal(driverName('target_idiosyncratic_vol_60'), 'Its volatility of its own');
  assert.equal(driverName('target_typical_move'), 'Its typical daily move');
  assert.equal(driverName('source_log_market_cap'), 'The source’s size');
  assert.equal(driverName('net_demand_firm_specific_realized_major_novel'), 'Demand statements');
  assert.equal(
    driverName('count_input_cost_market_wide_forward_looking'),
    'Input cost statements across the market'
  );
  assert.equal(driverName('tone_financial_condition'), 'Tone on financial condition');
  assert.equal(driverName('role_supplier'), 'Its role');
  assert.equal(driverName('guidance_change_revenue'), 'Guidance change: Revenue');
  // Nothing the model reads shows as a column's name.
  assert.equal(driverName('something_new'), 'Something new');
  const driver = (feature: string, impact: number): Driver => ({
    feature,
    group: 'content',
    value: 1,
    impact,
    width: 0,
  });
  assert.deepEqual(
    namedDrivers([
      driver('net_demand_firm_specific_realized_major_novel', 0.01),
      driver('vix', -0.004),
      driver('net_demand_firm_specific_realized_minor_novel', -0.007),
    ]).map(({ name, impact }) => [name, Number(impact.toFixed(3))]),
    [
      ['Expected market volatility (VIX)', -0.004],
      ['Demand statements', 0.003],
    ]
  );
});

test('coverage is stated against its promise, or not at all', () => {
  const record: Coverage = {
    kind: 'baseline',
    outcome: 'return',
    horizon_days: 1,
    nominal: 0.8,
    group: 'All companies',
    ranges: 1_234_567,
    coverage: 0.7973,
  };
  assert.equal(coverageSentence(record), '79.7% of 1,234,567 held, 80% promised');
  assert.match(coverageSentence({ ...record, coverage: null }), /^Too few/);
});

test('a coming release says when and what analysts expect', () => {
  const event: UpcomingEvent = {
    company: { cik: 1, symbol: 'ALP', name: 'Alpha' },
    release_date: '2022-10-27',
    estimated: false,
    time_of_day: 'after_close',
    consensus: { eps: 1.1, revenue: 4.3e9, feed: 'finnhub' },
    implied_move: null,
  };
  assert.equal(releaseTiming(event), 'after the close');
  assert.equal(releaseTiming({ ...event, estimated: true }), 'date estimated from past releases');
  assert.equal(consensusText(event.consensus), 'EPS $1.10, revenue $4.3B');
  assert.equal(consensusText({ eps: null, revenue: null, feed: 'finnhub' }), null);
  const revenue = (amount: number) =>
    consensusText({ eps: null, revenue: amount, feed: 'finnhub' });
  assert.equal(revenue(1.234e12), 'revenue $1.2T');
  assert.equal(revenue(815.6e6), 'revenue $816M');
  assert.equal(revenue(950_000), 'revenue $950,000');
});

const said: ShockStatement = {
  accession: 'a',
  channel: 'demand',
  subject: 'orders',
  quantity_direction: 'up',
  tone: 'positive',
  scope: 'firm_specific',
  timing: 'realized',
  magnitude: 'moderate',
  stated_change: null,
  control_subtype: 'not_applicable',
  novelty: null,
  quote: 'Orders rose.',
  masked: false,
  counterparties: [],
};

test('a disclosure is summed up only from its typed statements', () => {
  const say = (...statements: Partial<ShockStatement>[]) =>
    cardSentence(
      'Alpha',
      statements.map((fields) => ({ ...said, ...fields }))
    );
  assert.equal(
    say(
      { channel: 'demand', quantity_direction: 'up', magnitude: 'major' },
      { channel: 'demand', quantity_direction: 'down', magnitude: 'minor' },
      { channel: 'input_cost', quantity_direction: 'up', magnitude: 'minor' },
      { channel: 'supply', quantity_direction: 'down', magnitude: 'minor' }
    ),
    'Alpha says demand is rising and its costs are rising.'
  );
  assert.equal(
    say({
      channel: 'corporate_control',
      quantity_direction: 'not_applicable',
      control_subtype: 'acquired',
    }),
    'Alpha says it is being acquired.'
  );
  // Statements that cancel out, or say nothing with a way, make no sentence.
  assert.equal(
    say(
      { channel: 'demand', quantity_direction: 'up' },
      { channel: 'demand', quantity_direction: 'down' }
    ),
    null
  );
  assert.equal(say({ channel: 'idiosyncratic', quantity_direction: 'not_applicable' }), null);
});

test('an Event says what it is before its content is read', () => {
  assert.equal(
    eventSentence('Alpha', { event_class: 'earnings', material_kinds: [] }),
    'Alpha released results.'
  );
  assert.equal(
    eventSentence('Alpha', { event_class: 'earnings', material_kinds: ['exit_costs'] }),
    'Alpha released results and is closing or cutting operations.'
  );
  assert.equal(
    eventSentence('Alpha', { event_class: 'material', material_kinds: ['bankruptcy'] }),
    'Alpha filed for bankruptcy.'
  );
  assert.equal(eventLabel({ event_class: 'earnings', material_kinds: [] }), 'Results');
  assert.equal(
    eventLabel({ event_class: 'earnings', material_kinds: ['impairment'] }),
    'Results, Impairment'
  );
  assert.equal(
    eventLabel({ event_class: 'material', material_kinds: ['bankruptcy'] }),
    'Bankruptcy'
  );
  assert.equal(eventLabel({ event_class: 'material', material_kinds: [] }), 'Material event');
});

test('no sentence the app builds speaks of trading advice', () => {
  const channels = Object.keys(CHANNEL_NAMES) as ShockStatement['channel'][];
  const directions = ['up', 'down', 'not_applicable'] as const;
  const sentences = [
    ...channels.flatMap((channel) =>
      directions.map((quantity_direction) =>
        cardSentence('Alpha', [{ ...said, channel, quantity_direction }])
      )
    ),
    ...Object.keys(MATERIAL_KIND_NAMES).map((kind) =>
      eventSentence('Alpha', { event_class: 'material', material_kinds: [kind] })
    ),
    rangeSentence('Alpha', baseline, 1000),
  ];
  for (const sentence of sentences) {
    assert.doesNotMatch(sentence ?? '', /\b(buy|sell|price target|signal|opportunity)\b/i);
  }
});
