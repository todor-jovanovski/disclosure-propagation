import {
  RELATION_NAMES,
  ROLE_NAMES,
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
import { ROLE_COLORS } from '@/components/link-rows';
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
  linked: 'linked',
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
            No Earnings Events are expected over these sessions at your companies, the companies
            linked to them or those that move with them.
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

/** What an entry's company is to the user's: "Held", "Supplier of AAPL", "Moves with NVDA". */
function relationName(entry: Entry): string {
  if (entry.relation === 'linked' && entry.via && entry.role) {
    return `${ROLE_NAMES[entry.role].one} of ${companySymbol(entry.via)}`;
  }
  if (entry.relation === 'moves_with' && entry.via) {
    return `${RELATION_NAMES.moves_with} ${companySymbol(entry.via)}`;
  }
  return RELATION_NAMES[entry.relation];
}

function EntryRow({ entry }: { entry: Entry }) {
  const company = entry.event.company;
  const color =
    entry.relation === 'linked' && entry.role
      ? ROLE_COLORS[entry.role]
      : RELATION_COLORS[entry.relation];
  return (
    <Row
      leading={<Monogram company={company} />}
      label={companySymbol(company)}
      detail={displayName(company)}
      accessory={
        <Chips>
          <Chip label={relationName(entry)} color={color} />
          {entry.event.estimated ? <Chip label="Estimated" color="earnings" outlined /> : null}
        </Chips>
      }
      value="Earnings"
      onPress={() => router.push(`/company/${company.cik}`)}
    />
  );
}
