import {
  companySymbol,
  shortName,
  findRange,
  formatMoney,
  formatRange,
  formatShortDate,
  formatWeight,
  rangeSentence,
  type components,
} from '@disprop/shared';
import { useQueryClient } from '@tanstack/react-query';
import { router } from 'expo-router';
import { useState } from 'react';
import { StyleSheet } from 'react-native';

import { waiting } from '@/ambient/inbox';
import { useInbox } from '@/ambient/use-inbox';
import { useEvents, usePortfolio, usePortfolioHistory } from '@/api/hooks';
import { AllocationBar } from '@/components/allocation-bar';
import { Answer } from '@/components/answer';
import { AsOfBanner } from '@/components/as-of-banner';
import { eventRows } from '@/components/event-rows';
import { ActionButton } from '@/components/form';
import { DEFAULT_SPAN, HistoryChart, unavailable } from '@/components/history-chart';
import { Monogram } from '@/components/monogram';
import { OutlookFigure, useHorizon } from '@/components/outlook';
import { QueryState } from '@/components/query-state';
import { RangeBar, rangeExtent } from '@/components/ranges';
import { Row } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';

type Portfolio = components['schemas']['Portfolio'];
type Entry = components['schemas']['PortfolioEntry'];

const RECENT_EVENTS = 4;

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
      <AsOfBanner />
      <QueryState query={portfolio}>{(data) => <PortfolioSections portfolio={data} />}</QueryState>
      {events.data?.length ? (
        <Section title="Latest at your companies">
          {eventRows(events.data.slice(0, RECENT_EVENTS))}
        </Section>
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
      <>
        <Answer detail="Then this screen says how far your portfolio may move by the next close, and which releases could move it.">
          Tell the app what you hold.
        </Answer>
        <Section>
          <ActionButton primary title="Add holdings" onPress={() => router.push('/holdings')} />
        </Section>
      </>
    );
  }
  // One scale for every row's bar, so the rows compare.
  const extent = rangeExtent(
    portfolio.entries.flatMap((entry) => entry.ranges),
    [1]
  );
  const edit = { title: 'Edit', onPress: () => router.push('/holdings') };
  return (
    <>
      {portfolio.value !== null ? (
        <Outlook portfolio={portfolio} value={portfolio.value} />
      ) : (
        <WaitingUpdates />
      )}
      {holdings.length ? (
        <Section
          title="Holdings"
          lead="How far each may move by the next close, on one scale."
          action={edit}>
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
        <Section title="Watching" action={holdings.length ? undefined : edit}>
          {watched.map((entry) => (
            <EntryRow key={entry.company.cik} entry={entry} extent={extent} />
          ))}
        </Section>
      ) : null}
    </>
  );
}

/** How far the portfolio may move over the chosen horizon, said and drawn, over its value and its
 * past. */
function Outlook({ portfolio, value }: { portfolio: Portfolio; value: number }) {
  const outlook = useHorizon(portfolio.ranges);
  const [span, setSpan] = useState(DEFAULT_SPAN);
  const history = usePortfolioHistory(span.sessions);
  return (
    <>
      {outlook.inner ? (
        <Answer>{rangeSentence('your portfolio', outlook.inner, value)}</Answer>
      ) : null}
      <WaitingUpdates />
      <Section
        note={
          portfolio.range_note ??
          'These are Baseline ranges, from price history alone. A company’s own Event can move it ' +
            'beyond them.'
        }>
        {outlook.inner ? (
          <OutlookFigure ranges={portfolio.ranges} outlook={outlook} value={value} />
        ) : null}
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
      </Section>
    </>
  );
}

function EntryRow({ entry, extent }: { entry: Entry; extent: number }) {
  const range = findRange(entry.ranges, 1, 0.8);
  const next = entry.next_event;
  const facts = [
    entry.weight !== null ? `${formatWeight(entry.weight)} of the portfolio` : null,
    next ? `reports ${next.estimated ? 'about ' : ''}${formatShortDate(next.release_date)}` : null,
  ].filter(Boolean);
  return (
    <Row
      leading={<Monogram company={entry.company} />}
      label={shortName(entry.company)}
      detail={facts.join(', ') || companySymbol(entry.company)}
      value={
        range ? (
          formatRange(range)
        ) : (
          <ThemedText type="caption" themeColor="textSecondary" style={styles.note}>
            {entry.range_note}
          </ThemedText>
        )
      }
      below={
        range ? (
          <RangeBar ranges={entry.ranges} horizon={1} extent={extent} height={6} />
        ) : undefined
      }
      onPress={() => router.push(`/company/${entry.company.cik}`)}
    />
  );
}

const styles = StyleSheet.create({
  note: { textAlign: 'right' },
});
