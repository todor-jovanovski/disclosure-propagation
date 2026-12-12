import { RELATION_NAMES, formatDate, type components } from '@disprop/shared';
import { router } from 'expo-router';

import { useCalendar, usePortfolio } from '@/api/hooks';
import { AsOfBanner } from '@/components/as-of-banner';
import { QueryState } from '@/components/query-state';
import { rangeRows } from '@/components/ranges';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';

type Calendar = components['schemas']['Calendar'];
type Entry = components['schemas']['CalendarEntry'];

export default function WeekScreen() {
  const calendar = useCalendar();
  const portfolio = usePortfolio();
  return (
    <Screen refreshing={calendar.isRefetching} onRefresh={() => void calendar.refetch()}>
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
  return (
    <>
      {calendar.ranges.length || calendar.range_note ? (
        <Section
          title={
            days.length ? `${formatDate(days[0])} to ${formatDate(days[days.length - 1])}` : 'Week'
          }
          note={calendar.range_note}>
          {rangeRows(calendar.ranges, value, [5])}
        </Section>
      ) : null}
      {[...byDay].map(([day, entries]) => (
        <Section key={day} title={formatDate(day)}>
          {entries.map(entryRow)}
        </Section>
      ))}
      {byDay.size === 0 ? (
        <Section>
          <TextRow>
            No Earnings Events are expected this week at your companies or at those that move with
            them.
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

function entryRow(entry: Entry) {
  const company = entry.event.company;
  const relation =
    entry.relation === 'moves_with' && entry.via
      ? `${RELATION_NAMES.moves_with} ${entry.via.symbol ?? entry.via.name}`
      : RELATION_NAMES[entry.relation];
  return (
    <Row
      key={company.cik}
      label={company.symbol ?? `CIK ${company.cik}`}
      detail={`${company.name ?? ''} · ${relation}`}
      value="Earnings"
      valueDetail={entry.event.estimated ? 'estimated' : undefined}
      onPress={() => router.push(`/company/${company.cik}`)}
    />
  );
}
