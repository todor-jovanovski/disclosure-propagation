import {
  RELATION_NAMES,
  companySymbol,
  displayName,
  formatDate,
  formatShortDate,
  type Relation,
  type components,
} from '@disprop/shared';
import { router } from 'expo-router';

import { useCalendar, usePortfolio } from '@/api/hooks';
import { AsOfBanner } from '@/components/as-of-banner';
import { Chip, Chips } from '@/components/chip';
import { Monogram } from '@/components/monogram';
import { QueryState } from '@/components/query-state';
import { RangeStats } from '@/components/ranges';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { WeekStrip } from '@/components/week-strip';

type Calendar = components['schemas']['Calendar'];
type Entry = components['schemas']['CalendarEntry'];

const RELATION_COLORS = {
  holding: 'holding',
  watchlist: 'watchlist',
  moves_with: 'movesWith',
} as const;

export default function WeekScreen() {
  const calendar = useCalendar();
  const portfolio = usePortfolio();
  return (
    <Screen onRefresh={() => Promise.all([calendar.refetch(), portfolio.refetch()])}>
      <AsOfBanner />
      <QueryState query={calendar}>
        {(data) => <WeekSections calendar={data} value={portfolio.data?.value ?? null} />}
      </QueryState>
    </Screen>
  );
}

function WeekSections({ calendar, value }: { calendar: Calendar; value: number | null }) {
  const days = calendar.sessions;
  const byDay = new Map<string, Entry[]>();
  for (const entry of calendar.entries) {
    const day = entry.event.release_date;
    byDay.set(day, [...(byDay.get(day) ?? []), entry]);
  }
  const relations = new Map<string, Relation[]>(
    [...byDay].map(([day, entries]) => [day, entries.map((entry) => entry.relation)])
  );
  return (
    <>
      {days.length ? (
        <Section title={`${formatShortDate(days[0])} to ${formatShortDate(days[days.length - 1])}`}>
          <WeekStrip sessions={days} relations={relations} />
        </Section>
      ) : null}
      {calendar.ranges.length || calendar.range_note ? (
        <Section
          title="Portfolio over these sessions"
          note={
            calendar.range_note ??
            'The 80% Baseline range and, lighter, the 95% one, from price history alone.'
          }>
          <RangeStats
            ranges={calendar.ranges}
            value={value}
            horizons={[...new Set(calendar.ranges.map((range) => range.horizon_days))]}
          />
        </Section>
      ) : null}
      {[...byDay].map(([day, entries]) => (
        <Section key={day} title={formatDate(day)}>
          {entries.map((entry) => (
            <EntryRow key={entry.event.company.cik} entry={entry} />
          ))}
        </Section>
      ))}
      {byDay.size === 0 ? (
        <Section>
          <TextRow>
            No Earnings Events are expected over these sessions at your companies or at those that
            move with them.
          </TextRow>
        </Section>
      ) : null}
      <Section
        note={
          'Dates are estimated from each company’s reporting history. Pre-event forecasts join ' +
          'this calendar once the Predictive track is frozen.'
        }
      />
    </>
  );
}

function EntryRow({ entry }: { entry: Entry }) {
  const company = entry.event.company;
  const relation =
    entry.relation === 'moves_with' && entry.via
      ? `${RELATION_NAMES.moves_with} ${companySymbol(entry.via)}`
      : RELATION_NAMES[entry.relation];
  return (
    <Row
      leading={<Monogram company={company} />}
      label={companySymbol(company)}
      detail={displayName(company)}
      accessory={
        <Chips>
          <Chip label={relation} color={RELATION_COLORS[entry.relation]} />
          {entry.event.estimated ? <Chip label="Estimated" color="earnings" outlined /> : null}
        </Chips>
      }
      value="Earnings"
      onPress={() => router.push(`/company/${company.cik}`)}
    />
  );
}
