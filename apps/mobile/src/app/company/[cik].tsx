import {
  ROLE_NAMES,
  companySymbol,
  consensusText,
  coverageSentence,
  displayName,
  formatDate,
  formatDaysUntil,
  formatPrice,
  formatWeight,
  rangeSentence,
  releaseTiming,
  shortName,
  type Link,
  type LinkRole,
  type UpcomingEvent,
  type components,
} from '@disprop/shared';
import { useQueryClient } from '@tanstack/react-query';
import { Stack, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { useCompany, usePriceHistory } from '@/api/hooks';
import { Answer } from '@/components/answer';
import { AsOfBanner } from '@/components/as-of-banner';
import { DateTile } from '@/components/date-tile';
import { eventRows } from '@/components/event-rows';
import { HEADLINES_NOTE, headlineRows } from '@/components/headline-rows';
import { DEFAULT_SPAN, HistoryChart, unavailable } from '@/components/history-chart';
import { LinkRow, ROLES, linkKey, useLinkGraph } from '@/components/link-rows';
import { Monogram } from '@/components/monogram';
import { GraphLegend, NetworkGraph } from '@/components/network-graph';
import { OutlookFigure, useHorizon } from '@/components/outlook';
import { partnerRows } from '@/components/partner-rows';
import { QueryState } from '@/components/query-state';
import { Quote } from '@/components/quote';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

type Detail = components['schemas']['CompanyDetail'];
type Network = components['schemas']['CompanyNetwork'];
// Rows shown of a list before "Show all".
const ROWS_SHOWN = 5;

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
  const outlook = useHorizon(detail.ranges);
  const record = detail.track_record.find(
    (one) => one.horizon_days === outlook.horizon && Math.abs(one.nominal - 0.8) < 1e-9
  );
  const measuredOn = detail.moves_with[0]?.measured_on;
  return (
    <>
      <Stack.Screen options={{ title: companySymbol(company) }} />
      <View style={styles.header}>
        <Monogram company={company} size={52} />
        <View style={styles.names}>
          <ThemedText type="heading" numberOfLines={2}>
            {displayName(company)}
          </ThemedText>
          {detail.industry ? (
            <ThemedText type="caption" themeColor="textSecondary">
              {detail.industry}
            </ThemedText>
          ) : null}
        </View>
      </View>
      {outlook.inner ? <Answer>{rangeSentence(shortName(company), outlook.inner)}</Answer> : null}
      <Section
        note={
          detail.range_note ??
          'Baseline ranges, from price history alone.' +
            (record ? ` For companies its size, ${coverageSentence(record)}.` : '')
        }>
        {outlook.inner ? <OutlookFigure ranges={detail.ranges} outlook={outlook} /> : null}
        {detail.price ? <PriceHistory detail={detail} price={detail.price} /> : null}
      </Section>
      {next ? <NextRelease next={next} asOf={detail.as_of} /> : null}
      {detail.network ? (
        <NetworkSections company={company} network={detail.network} />
      ) : (
        <Section title="Who it is linked to">
          <TextRow>
            The customers, suppliers and competitors that filings name appear here once the language
            model has read the annual reports, each with the sentence that states it.
          </TextRow>
        </Section>
      )}
      <EventSection
        title="What it has disclosed"
        events={detail.recent_events}
        showCompany={false}
      />
      {detail.moves_with.length ? (
        <Section
          title="Stocks that move like it"
          lead="A correlation of daily returns, not a link between the companies."
          note={`Over the year to ${formatDate(measuredOn!)}; closer means more alike.`}>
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

/** Past Events, the latest first. */
function EventSection({
  title,
  events,
  showCompany,
}: {
  title: string;
  events: Detail['recent_events'];
  showCompany: boolean;
}) {
  const [all, setAll] = useState(false);
  if (!events.length) return null;
  const shown = all ? events : events.slice(0, ROWS_SHOWN);
  return (
    <Section
      title={title}
      action={
        events.length > shown.length
          ? { title: `Show all ${events.length}`, onPress: () => setAll(true) }
          : undefined
      }>
      {eventRows(shown, showCompany)}
    </Section>
  );
}

/** The next Earnings Event, with what analysts and option prices expect of it, for context. */
function NextRelease({ next, asOf }: { next: UpcomingEvent; asOf: string }) {
  const expected = consensusText(next.consensus);
  const implied = next.implied_move;
  return (
    <Section
      title="Next results"
      note={
        expected || implied
          ? 'What analysts and option prices expect is context from other sources; no range or forecast here reads it.'
          : null
      }>
      <Row
        leading={<DateTile date={next.release_date} tone="earnings" />}
        label={capitalized(formatDaysUntil(next.release_date, asOf))}
        detail={`${formatDate(next.release_date)}, ${releaseTiming(next)}`}
        fullDetail
      />
      {expected ? <Row label="Analysts expect" value={expected} /> : null}
      {implied ? (
        <Row
          label="Option prices imply"
          detail={`From options expiring ${formatDate(implied.expiry)}`}
          value={`±${(implied.move * 100).toFixed(1)}%`}
        />
      ) : null}
    </Section>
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
        name: shortName(partner.company),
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
    : `${symbol}’s own annual reports are not read for links yet; these come from the reports of ` +
      'the companies that name it.';
  return (
    <>
      <Section
        title="Who it is linked to"
        lead={
          network.links.length ? 'Closer and thicker means more depends on it. Tap to open.' : null
        }
        note={source}>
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
          <TextRow>No link is known at this moment.</TextRow>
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
          title="Customers and suppliers it does not name"
          note="From its latest annual report read.">
          {network.unnamed_dependencies.map((item) => (
            <View key={`${item.accession}-${item.label}`} style={styles.unnamed}>
              <ThemedText type="strong">
                {item.label}
                {item.share !== null
                  ? `, ${formatWeight(item.share)} of ${item.share_of === 'not_stated' ? 'the total' : item.share_of}`
                  : ''}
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
      <EventSection title="Latest at linked companies" events={network.linked_events} showCompany />
    </>
  );
}

function RoleSection({ role, links }: { role: LinkRole; links: Link[] }) {
  const [all, setAll] = useState(false);
  if (!links.length) return null;
  const shown = all ? links : links.slice(0, ROWS_SHOWN);
  const many = ROLE_NAMES[role].many;
  return (
    <Section
      title={`${many} (${links.length})`}
      action={
        links.length > shown.length
          ? { title: `Show all ${links.length}`, onPress: () => setAll(true) }
          : undefined
      }>
      {shown.map((link) => (
        <LinkRow key={linkKey(link)} link={link} />
      ))}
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

function capitalized(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const styles = StyleSheet.create({
  header: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.three,
    paddingHorizontal: Spacing.one,
  },
  names: { flex: 1, gap: Spacing.half },
  unnamed: { padding: Spacing.three, gap: Spacing.two + Spacing.half },
});
