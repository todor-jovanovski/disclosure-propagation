import {
  ROLE_NAMES,
  companySymbol,
  displayName,
  formatDate,
  formatDaysUntil,
  formatPrice,
  formatWeight,
  type Link,
  type LinkRole,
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
import { HEADLINES_NOTE, headlineRows } from '@/components/headline-rows';
import { DEFAULT_SPAN, HistoryChart, unavailable } from '@/components/history-chart';
import { LinkRow, ROLES, linkKey, useLinkGraph } from '@/components/link-rows';
import { Monogram } from '@/components/monogram';
import { GraphLegend, NetworkGraph } from '@/components/network-graph';
import { partnerRows } from '@/components/partner-rows';
import { QueryState } from '@/components/query-state';
import { Quote } from '@/components/quote';
import { RangeStats } from '@/components/ranges';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

type Detail = components['schemas']['CompanyDetail'];
type Network = components['schemas']['CompanyNetwork'];
// Rows shown per role before "Show all".
const ROWS_SHOWN = 6;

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
      {detail.network ? (
        <NetworkSections company={company} network={detail.network} />
      ) : (
        <Section title="Links">
          <TextRow>
            Customers, suppliers and competitors named in filings appear here once the company
            network is published, each with the filing evidence behind it.
          </TextRow>
        </Section>
      )}
      {detail.moves_with.length ? (
        <Section
          title="Moves with"
          note={
            `The companies whose daily returns moved most with ${companySymbol(company)}’s over ` +
            `the year to ${formatDate(measuredOn!)}, closer for a higher correlation. ` +
            'A return correlation, not a company link.'
          }>
          <MovesWithGraph detail={detail} />
          {partnerRows(detail.moves_with)}
        </Section>
      ) : null}
      {detail.headlines.length ? (
        <Section title="Headlines" note={HEADLINES_NOTE}>
          {headlineRows(detail.headlines)}
        </Section>
      ) : null}
    </>
  );
}

function MovesWithGraph({ detail }: { detail: Detail }) {
  const theme = useTheme();
  return (
    <NetworkGraph
      center={detail.company}
      line="dashed"
      nodes={detail.moves_with.map((partner) => ({
        key: String(partner.company.cik),
        company: partner.company,
        name: displayName(partner.company),
        strength: partner.correlation,
        caption: partner.correlation.toFixed(2),
        color: theme.movesWith,
      }))}
      onPress={(partner) => router.push(`/company/${partner.cik}`)}
    />
  );
}

/** The company's Links by role, drawn as its one-hop graph, its Unnamed dependencies and its
 * linked firms' recent Events. */
function NetworkSections({ company, network }: { company: Detail['company']; network: Network }) {
  const { nodes, legend } = useLinkGraph(network.links);
  const symbol = companySymbol(company);
  const source = network.reports_read
    ? `From ${symbol}’s annual reports and those of the companies that name it.`
    : `${symbol}’s own annual reports are not read for Links yet; these come from the reports of ` +
      'the companies that name it.';
  return (
    <>
      <Section
        title="Links"
        note={
          network.links.length
            ? `${source} Closer and thicker for a stronger Dependency; tap a company to open it.`
            : source
        }>
        {network.links.length ? (
          <View>
            <NetworkGraph
              center={company}
              line="solid"
              nodes={nodes}
              onPress={(other) => router.push(`/company/${other.cik}`)}
            />
            <GraphLegend items={legend} />
          </View>
        ) : (
          <TextRow>No Links are known at this moment.</TextRow>
        )}
      </Section>
      {ROLES.map((role) => (
        <RoleSection
          key={role}
          role={role}
          links={network.links.filter((link) => link.role === role)}
        />
      ))}
      {network.unnamed_dependencies.length ? (
        <Section
          title="Unnamed dependencies"
          note="Reliance on counterparties the filing does not name, from its latest annual report read.">
          {network.unnamed_dependencies.map((item) => (
            <View key={`${item.accession}-${item.label}`} style={styles.unnamed}>
              <ThemedText type="strong">
                {item.label}
                {item.share !== null
                  ? ` · ${formatWeight(item.share)} of ${item.share_of === 'not_stated' ? 'the total' : item.share_of}`
                  : ''}
              </ThemedText>
              <ThemedText type="caption" themeColor="textSecondary">
                An unnamed {item.role}
              </ThemedText>
              <Quote
                text={item.quote}
                source={`${symbol}’s annual report, ${formatDate(item.accepted_at.slice(0, 10))}`}
                url={item.url}
              />
            </View>
          ))}
        </Section>
      ) : null}
      {network.linked_events.length ? (
        <Section title="Recent Events at linked companies">
          {eventRows(network.linked_events)}
        </Section>
      ) : null}
    </>
  );
}

function RoleSection({ role, links }: { role: LinkRole; links: Link[] }) {
  const [all, setAll] = useState(false);
  if (!links.length) return null;
  const shown = all ? links : links.slice(0, ROWS_SHOWN);
  return (
    <Section title={`${ROLE_NAMES[role].many} (${links.length})`}>
      {shown.map((link) => (
        <LinkRow key={linkKey(link)} link={link} />
      ))}
      {links.length > shown.length ? (
        <Row
          label={`Show all ${links.length}`}
          onPress={() => setAll(true)}
          accessibilityLabel={`Show all ${links.length} ${ROLE_NAMES[role].many.toLowerCase()}`}
        />
      ) : null}
    </Section>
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
  unnamed: { padding: Spacing.three, gap: Spacing.two },
});
