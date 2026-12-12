import { findRange, formatDate, formatMoney, formatRange, type components } from '@disprop/shared';
import { Link, Stack, router } from 'expo-router';

import { useEvents, usePortfolio } from '@/api/hooks';
import { AsOfBanner } from '@/components/as-of-banner';
import { eventRows } from '@/components/event-rows';
import { ActionButton } from '@/components/form';
import { QueryState } from '@/components/query-state';
import { rangeRows } from '@/components/ranges';
import { Row } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';

type Portfolio = components['schemas']['Portfolio'];
type Entry = components['schemas']['PortfolioEntry'];

const RECENT_EVENTS = 5;

export default function PortfolioScreen() {
  const portfolio = usePortfolio();
  const events = useEvents();
  return (
    <Screen
      refreshing={portfolio.isRefetching}
      onRefresh={() => {
        void portfolio.refetch();
        void events.refetch();
      }}>
      <Stack.Screen
        options={{
          headerRight: () => (
            <Link href="/holdings">
              <ThemedText type="link">Edit</ThemedText>
            </Link>
          ),
        }}
      />
      <AsOfBanner />
      <QueryState query={portfolio}>{(data) => <PortfolioSections portfolio={data} />}</QueryState>
      {events.data?.length ? (
        <Section title="Recent Events">{eventRows(events.data.slice(0, RECENT_EVENTS))}</Section>
      ) : null}
    </Screen>
  );
}

function PortfolioSections({ portfolio }: { portfolio: Portfolio }) {
  const holdings = portfolio.entries.filter((entry) => entry.relation === 'holding');
  const watched = portfolio.entries.filter((entry) => entry.relation === 'watchlist');
  if (!portfolio.entries.length) {
    return (
      <Section note="Enter tickers and share counts to see their ranges and upcoming Events.">
        <ActionButton title="Add holdings" onPress={() => router.push('/holdings')} />
      </Section>
    );
  }
  return (
    <>
      {portfolio.value !== null ? (
        <Section
          title="Portfolio"
          note={
            portfolio.range_note ??
            'Baseline ranges from price history alone; an Event can move a holding beyond them.'
          }>
          <Row
            label="Value"
            detail={
              portfolio.session ? `At the close of ${formatDate(portfolio.session)}` : undefined
            }
            value={formatMoney(portfolio.value)}
          />
          {rangeRows(portfolio.ranges, portfolio.value)}
        </Section>
      ) : null}
      {holdings.length ? <Section title="Holdings">{holdings.map(entryRow)}</Section> : null}
      {watched.length ? <Section title="Watchlist">{watched.map(entryRow)}</Section> : null}
    </>
  );
}

function entryRow(entry: Entry) {
  const range = findRange(entry.ranges, 1, 0.8);
  const weight = entry.weight !== null ? ` · ${Math.round(entry.weight * 100)}%` : '';
  const next = entry.next_event
    ? `Earnings ${entry.next_event.estimated ? '~' : ''}${formatDate(entry.next_event.release_date)}`
    : undefined;
  return (
    <Row
      key={entry.company.cik}
      label={entry.company.symbol ?? `CIK ${entry.company.cik}`}
      detail={`${entry.company.name ?? ''}${weight}`}
      value={range ? `${formatRange(range)} a day` : (entry.range_note ?? undefined)}
      valueDetail={next}
      onPress={() => router.push(`/company/${entry.company.cik}`)}
    />
  );
}
