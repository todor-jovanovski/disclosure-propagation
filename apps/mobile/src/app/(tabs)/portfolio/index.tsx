import {
  companySymbol,
  displayName,
  findRange,
  formatMoney,
  formatRange,
  formatShortDate,
  formatWeight,
  type components,
} from '@disprop/shared';
import { useQueryClient } from '@tanstack/react-query';
import { Link, Stack, router } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { waiting } from '@/ambient/inbox';
import { useInbox } from '@/ambient/use-inbox';
import { useEvents, usePortfolio, usePortfolioHistory } from '@/api/hooks';
import { AllocationBar } from '@/components/allocation-bar';
import { AsOfBanner } from '@/components/as-of-banner';
import { Chip, Chips } from '@/components/chip';
import { eventRows } from '@/components/event-rows';
import { ActionButton } from '@/components/form';
import { DEFAULT_SPAN, HistoryChart, unavailable } from '@/components/history-chart';
import { Monogram } from '@/components/monogram';
import { QueryState } from '@/components/query-state';
import { RangeGauge, RangeStats, rangeExtent } from '@/components/ranges';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';

type Portfolio = components['schemas']['Portfolio'];
type Entry = components['schemas']['PortfolioEntry'];

const RECENT_EVENTS = 5;
const RANGES_NOTE =
  'Bars show 80% Baseline ranges and, lighter, 95% ones, from price history alone; an Event can ' +
  'move a holding beyond them.';

export default function PortfolioScreen() {
  const portfolio = usePortfolio();
  const events = useEvents();
  const queries = useQueryClient();
  return (
    <Screen
      onRefresh={() =>
        Promise.all([
          queries.refetchQueries({ queryKey: ['portfolio'], type: 'active' }),
          events.refetch(),
        ])
      }>
      <Stack.Screen
        options={{
          // Android puts the title beside the left button unless centered, as iOS always does.
          headerTitleAlign: 'center',
          headerLeft: () => (
            <Link href="/updates">
              <ThemedText type="link">Updates</ThemedText>
            </Link>
          ),
          headerRight: () => (
            <Link href="/holdings">
              <ThemedText type="link">Edit</ThemedText>
            </Link>
          ),
        }}
      />
      <AsOfBanner />
      <WaitingUpdates />
      <QueryState query={portfolio}>{(data) => <PortfolioSections portfolio={data} />}</QueryState>
      {events.data?.length ? (
        <Section title="Recent Events">{eventRows(events.data.slice(0, RECENT_EVENTS))}</Section>
      ) : null}
    </Screen>
  );
}

/** The updates waiting on the widget and in the Digest, when there are any. */
function WaitingUpdates() {
  const { items } = useInbox();
  const unopened = waiting(items);
  if (!unopened.length) return null;
  return (
    <Section>
      <Row
        label={unopened.length === 1 ? '1 update waiting' : `${unopened.length} updates waiting`}
        detail={unopened[0].title}
        onPress={() => router.push('/updates')}
      />
    </Section>
  );
}

function PortfolioSections({ portfolio }: { portfolio: Portfolio }) {
  const holdings = portfolio.entries.filter((entry) => entry.relation === 'holding');
  const watched = portfolio.entries.filter((entry) => entry.relation === 'watchlist');
  if (!portfolio.entries.length) {
    return (
      <Section note="Enter tickers and share counts to see their ranges and upcoming Events.">
        <TextRow>No holdings yet.</TextRow>
        <ActionButton title="Add holdings" onPress={() => router.push('/holdings')} />
      </Section>
    );
  }
  // One scale for every row's gauge, so the rows compare.
  const extent = rangeExtent(
    portfolio.entries.flatMap((entry) => entry.ranges),
    [1]
  );
  return (
    <>
      {portfolio.value !== null ? (
        <Section note={portfolio.range_note ?? RANGES_NOTE}>
          <ValueHistory portfolio={portfolio} value={portfolio.value} />
          <RangeStats ranges={portfolio.ranges} value={portfolio.value} />
        </Section>
      ) : null}
      {holdings.length ? (
        <Section title="Holdings">
          <AllocationBar
            shares={holdings.map((entry) => ({
              company: entry.company,
              weight: entry.weight ?? 0,
            }))}
          />
          {holdings.map((entry) => (
            <EntryRow key={entry.company.cik} entry={entry} extent={extent} />
          ))}
        </Section>
      ) : null}
      {watched.length ? (
        <Section title="Watchlist">
          {watched.map((entry) => (
            <EntryRow key={entry.company.cik} entry={entry} extent={extent} />
          ))}
        </Section>
      ) : null}
    </>
  );
}

function ValueHistory({ portfolio, value }: { portfolio: Portfolio; value: number }) {
  const [span, setSpan] = useState(DEFAULT_SPAN);
  const history = usePortfolioHistory(span.sessions);
  return (
    <HistoryChart
      value={value}
      session={portfolio.session}
      points={history.data?.values}
      ranges={portfolio.ranges}
      span={span}
      onSpan={setSpan}
      format={formatMoney}
      unavailable={unavailable(history.error, history.data?.values, history.data?.note)}
    />
  );
}

function EntryRow({ entry, extent }: { entry: Entry; extent: number }) {
  const range = findRange(entry.ranges, 1, 0.8);
  const next = entry.next_event;
  return (
    <Row
      leading={<Monogram company={entry.company} />}
      label={companySymbol(entry.company)}
      detail={displayName(entry.company)}
      accessory={
        entry.weight !== null || next ? (
          <Chips>
            {entry.weight !== null ? <Chip label={formatWeight(entry.weight)} /> : null}
            {next ? (
              <Chip
                label={`Earnings ${next.estimated ? '~' : ''}${formatShortDate(next.release_date)}`}
                color="earnings"
                outlined={next.estimated}
              />
            ) : null}
          </Chips>
        ) : undefined
      }
      value={
        range ? (
          <View style={styles.range}>
            <ThemedText type="value">{formatRange(range)}</ThemedText>
            <RangeGauge ranges={entry.ranges} horizon={1} extent={extent} height={6} />
          </View>
        ) : (
          <ThemedText type="caption" themeColor="textSecondary" style={styles.note}>
            {entry.range_note}
          </ThemedText>
        )
      }
      valueDetail={range ? 'a day, 80%' : undefined}
      onPress={() => router.push(`/company/${entry.company.cik}`)}
    />
  );
}

const styles = StyleSheet.create({
  range: { width: 92, alignItems: 'flex-end', gap: Spacing.one },
  note: { maxWidth: 120, textAlign: 'right' },
});
