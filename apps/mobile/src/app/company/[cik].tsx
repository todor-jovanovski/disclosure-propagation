import {
  companySymbol,
  displayName,
  formatDate,
  formatDaysUntil,
  formatPrice,
  type components,
} from '@disprop/shared';
import { useQueryClient } from '@tanstack/react-query';
import { Stack, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { useCompany, usePriceHistory } from '@/api/hooks';
import { AsOfBanner } from '@/components/as-of-banner';
import { Chip } from '@/components/chip';
import { DateTile } from '@/components/date-tile';
import { eventRows } from '@/components/event-rows';
import { DEFAULT_SPAN, HistoryChart, unavailable } from '@/components/history-chart';
import { Monogram } from '@/components/monogram';
import { NetworkGraph } from '@/components/network-graph';
import { partnerRows } from '@/components/partner-rows';
import { QueryState } from '@/components/query-state';
import { RangeStats } from '@/components/ranges';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';

type Detail = components['schemas']['CompanyDetail'];

export default function CompanyScreen() {
  const { cik } = useLocalSearchParams<{ cik: string }>();
  const company = useCompany(Number(cik));
  const queries = useQueryClient();
  return (
    <Screen
      onRefresh={() =>
        queries.refetchQueries({ queryKey: ['company', Number(cik)], type: 'active' })
      }>
      <AsOfBanner />
      <QueryState query={company}>{(data) => <CompanySections detail={data} />}</QueryState>
    </Screen>
  );
}

function CompanySections({ detail }: { detail: Detail }) {
  const { company, next_event: next } = detail;
  const measuredOn = detail.moves_with[0]?.measured_on;
  return (
    <>
      <Stack.Screen options={{ title: companySymbol(company) }} />
      <Section
        note={
          detail.range_note ??
          'Bars show 80% Baseline ranges and, lighter, 95% ones, from price history alone. ' +
            'Prices are adjusted for later splits and distributions.'
        }>
        <View style={styles.header}>
          <Monogram company={company} size={48} />
          <View style={styles.names}>
            <ThemedText type="heading" numberOfLines={2}>
              {displayName(company)}
            </ThemedText>
            {detail.industry ? (
              <ThemedText type="small" themeColor="textSecondary">
                {detail.industry}
              </ThemedText>
            ) : null}
          </View>
        </View>
        {detail.price ? <PriceHistory detail={detail} price={detail.price} /> : null}
        <RangeStats ranges={detail.ranges} />
      </Section>
      {next ? (
        <Section title="Next Earnings Event">
          <Row
            leading={<DateTile date={next.release_date} tone="earnings" />}
            label={formatDate(next.release_date)}
            detail={formatDaysUntil(next.release_date, detail.as_of)}
            accessory={
              next.estimated ? (
                <Chip label="Estimated from its reporting history" color="earnings" outlined />
              ) : undefined
            }
          />
        </Section>
      ) : null}
      {detail.recent_events.length ? (
        <Section title="Recent Events">{eventRows(detail.recent_events, false)}</Section>
      ) : null}
      <Section title="Links">
        <TextRow>
          Customers, suppliers and competitors named in filings appear here once the company network
          is published, each with the filing evidence behind it.
        </TextRow>
      </Section>
      {detail.moves_with.length ? (
        <Section
          title="Moves with"
          note={
            `The companies whose daily returns moved most with ${companySymbol(company)}’s over ` +
            `the year to ${formatDate(measuredOn!)}, closer for a higher correlation. ` +
            'A return correlation, not a company link.'
          }>
          <NetworkGraph
            center={company}
            neighbors={detail.moves_with.map((partner) => ({
              company: partner.company,
              strength: partner.correlation,
              caption: partner.correlation.toFixed(2),
            }))}
            onPress={(partner) => router.push(`/company/${partner.cik}`)}
          />
          {partnerRows(detail.moves_with)}
        </Section>
      ) : null}
    </>
  );
}

function PriceHistory({ detail, price }: { detail: Detail; price: NonNullable<Detail['price']> }) {
  const [span, setSpan] = useState(DEFAULT_SPAN);
  const history = usePriceHistory(detail.company.cik, span.sessions);
  return (
    <HistoryChart
      value={price.close}
      session={price.session}
      points={history.data?.closes.map(({ session, close }) => ({ session, value: close }))}
      ranges={detail.ranges}
      span={span}
      onSpan={setSpan}
      format={formatPrice}
      unavailable={unavailable(history.error, history.data?.closes)}
    />
  );
}

const styles = StyleSheet.create({
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.three,
    padding: Spacing.three,
  },
  names: { flex: 1, gap: Spacing.half },
});
