import {
  ROLE_NAMES,
  companySymbol,
  consensusText,
  shortName,
  findRange,
  forecastRange,
  formatDate,
  formatRange,
  formatReturn,
  rangeSentence,
  releaseTiming,
  type components,
} from '@disprop/shared';
import { router } from 'expo-router';

import { useCalendar, usePortfolio } from '@/api/hooks';
import { Answer } from '@/components/answer';
import { AsOfBanner } from '@/components/as-of-banner';
import { Chip, Chips } from '@/components/chip';
import { ROLE_COLORS } from '@/components/link-rows';
import { Monogram } from '@/components/monogram';
import { QueryState } from '@/components/query-state';
import { RangeFigure } from '@/components/ranges';
import { Row } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { WeekDays } from '@/components/week-days';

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

const isOwn = (entry: Entry) => entry.relation === 'holding' || entry.relation === 'watchlist';

function WeekSections({ calendar, value }: { calendar: Calendar; value: number | null }) {
  const days = calendar.sessions;
  const byDay = new Map<string, Entry[]>();
  for (const entry of calendar.entries) {
    const day = entry.event.release_date;
    byDay.set(day, [...(byDay.get(day) ?? []), entry]);
  }
  const counts = new Map(
    [...byDay].map(([day, entries]) => [
      day,
      { own: entries.filter(isOwn).length, all: entries.length },
    ])
  );
  const horizon = calendar.ranges[0]?.horizon_days;
  const inner = horizon ? findRange(calendar.ranges, horizon, 0.8) : undefined;
  return (
    <>
      <Answer detail={inner ? rangeSentence('your portfolio', inner, value) : null}>
        {weekAnswer(calendar.entries)}
      </Answer>
      <Section
        note={
          calendar.range_note ??
          (inner?.kind === 'impact'
            ? 'The range holds the week’s forecast releases as well as ordinary days.'
            : 'The range comes from price history alone, without the week’s releases.')
        }>
        {days.length ? <WeekDays sessions={days} counts={counts} /> : null}
        {inner ? (
          <RangeFigure ranges={calendar.ranges} horizon={inner.horizon_days} value={value} />
        ) : null}
      </Section>
      {[...byDay].map(([day, entries]) => (
        <Section key={day} title={formatDate(day).replace(/, \d{4}$/, '')}>
          {entries.map((entry) => (
            <EntryRow key={entry.event.company.cik} entry={entry} />
          ))}
        </Section>
      ))}
    </>
  );
}

/** Who reports this week, in one sentence, the user's own companies by name. */
function weekAnswer(entries: Entry[]): string {
  if (!entries.length) return 'No company near your portfolio is expected to report this week.';
  const own = entries.filter(isOwn).map((entry) => shortName(entry.event.company));
  const others = entries.length - own.length;
  const near = others === 1 ? 'one company' : `${others} companies`;
  if (!own.length) {
    return `None of your companies reports this week, but ${near} near them ${others === 1 ? 'does' : 'do'}.`;
  }
  const named =
    own.length > 3
      ? `${own.slice(0, 2).join(', ')} and ${own.length - 2} more of your companies`
      : own.join(own.length === 2 ? ' and ' : ', ').replace(/, ([^,]*)$/, ' and $1');
  const report = own.length === 1 ? 'reports' : 'report';
  return `${named} ${report} this week${others ? `, and ${near} near them` : ''}.`;
}

/** What an entry's company is to the user's: "Held", "Supplier of AAPL", "Moves with NVDA". */
function relationName(entry: Entry): string {
  if (entry.relation === 'linked' && entry.via && entry.role) {
    return `${ROLE_NAMES[entry.role].one} of ${companySymbol(entry.via)}`;
  }
  if (entry.relation === 'moves_with' && entry.via) {
    return `Moves with ${companySymbol(entry.via)}`;
  }
  return entry.relation === 'holding' ? 'You hold it' : 'You watch it';
}

function EntryRow({ entry }: { entry: Entry }) {
  const { event, forecast } = entry;
  const color =
    entry.relation === 'linked' && entry.role
      ? ROLE_COLORS[entry.role]
      : RELATION_COLORS[entry.relation];
  const expected = consensusText(event.consensus);
  const context = [
    releaseTiming(event),
    expected ? `analysts expect ${expected}` : null,
    entry.portfolio_impact !== null
      ? `${formatReturn(entry.portfolio_impact)} expected on your portfolio`
      : null,
  ].filter(Boolean);
  const value = forecast
    ? { value: formatRange(forecastRange(forecast)), detail: 'forecast' }
    : event.implied_move
      ? { value: `±${(event.implied_move.move * 100).toFixed(1)}%`, detail: 'options imply' }
      : null;
  return (
    <Row
      leading={<Monogram company={event.company} />}
      label={shortName(event.company)}
      detail={capitalized(context.join(', '))}
      fullDetail
      accessory={
        <Chips>
          <Chip label={relationName(entry)} color={color} />
        </Chips>
      }
      value={value?.value}
      valueDetail={value?.detail}
      onPress={() => router.push(`/company/${event.company.cik}`)}
    />
  );
}

function capitalized(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}
