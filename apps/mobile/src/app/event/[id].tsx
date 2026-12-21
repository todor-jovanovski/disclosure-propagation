import {
  MATERIAL_KIND_NAMES,
  RELEASE_KIND_NAMES,
  ROLE_NAMES,
  companySymbol,
  displayName,
  eventName,
  findRange,
  formatRange,
  linkStrength,
  type components,
} from '@disprop/shared';
import { Stack, router, useLocalSearchParams } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import { useOpened } from '@/ambient/use-opened';
import { useEvent } from '@/api/hooks';
import { AsOfBanner } from '@/components/as-of-banner';
import { Chip, Chips } from '@/components/chip';
import { ROLE_COLORS, linkKey, useLinkGraph } from '@/components/link-rows';
import { Monogram } from '@/components/monogram';
import { HEADLINES_NOTE, headlineRows } from '@/components/headline-rows';
import { GraphLegend, NetworkGraph } from '@/components/network-graph';
import { partnerRows } from '@/components/partner-rows';
import { QueryState } from '@/components/query-state';
import { RangeGauge, rangeExtent } from '@/components/ranges';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ChannelBalance, StatementView, figureRows, guidanceRows } from '@/components/shock-card';
import { ThemedText } from '@/components/themed-text';
import { Timeline } from '@/components/timeline';
import { Spacing } from '@/constants/theme';
import { timeline } from '@/events/timeline';

type Detail = components['schemas']['EventDetail'];
type Card = components['schemas']['ShockCard'];
type Target = components['schemas']['Target'];

export default function EventScreen() {
  const { id, source } = useLocalSearchParams<{ id: string; source?: string }>();
  const event = useEvent(id);
  // Once per visit: the sections mount again whenever the Event loads as of a new moment.
  useOpened(id, source);
  return (
    <Screen onRefresh={() => event.refetch()}>
      <AsOfBanner />
      <QueryState query={event}>{(data) => <EventSections detail={data} />}</QueryState>
    </Screen>
  );
}

function EventSections({ detail }: { detail: Detail }) {
  const { event, shock_card: card } = detail;
  const company = event.company;
  return (
    <>
      <Stack.Screen options={{ title: companySymbol(company) }} />
      <Section>
        <View style={styles.header}>
          <ThemedText type="title">{eventName({ ...event, material_kinds: [] })}</ThemedText>
          {event.material_kinds.length || card?.release_kind ? (
            <Chips>
              {card?.release_kind ? (
                <Chip label={RELEASE_KIND_NAMES[card.release_kind]} color="earnings" />
              ) : null}
              {event.material_kinds.map((kind) => (
                <Chip key={kind} label={MATERIAL_KIND_NAMES[kind] ?? kind} color="material" />
              ))}
            </Chips>
          ) : null}
        </View>
        <Row
          leading={<Monogram company={company} />}
          label={companySymbol(company)}
          detail={displayName(company)}
          onPress={() => router.push(`/company/${company.cik}`)}
        />
      </Section>
      <Section
        title="Timeline"
        note="Each filing opens on EDGAR. Day 0 is the first session that could react to the disclosure.">
        <Timeline steps={timeline(event)} />
      </Section>
      {card ? (
        <ShockCardSections card={card} source={companySymbol(company)} />
      ) : (
        <Section title="Shock card">
          <TextRow>
            The disclosure’s content, typed with verbatim quotes, appears here once the language
            model has read it.
          </TextRow>
        </Section>
      )}
      {detail.targets ? <TargetSection detail={detail} targets={detail.targets} /> : null}
      {detail.moves_with.length ? (
        <Section
          title={`Moves with ${companySymbol(company)}`}
          note="A return correlation, not a company link: it says nothing of how this disclosure spreads.">
          {partnerRows(detail.moves_with)}
        </Section>
      ) : null}
      {detail.headlines.length ? (
        <Section
          title={`Headlines on ${companySymbol(company)}`}
          note={`From the close before the Announcement window through its close. ${HEADLINES_NOTE}`}>
          {headlineRows(detail.headlines)}
        </Section>
      ) : null}
    </>
  );
}

/** The Shock card: its statements' Channels at a glance, each statement with its quote, then the
 * Reported figures and guidance. */
function ShockCardSections({ card, source }: { card: Card; source: string }) {
  return (
    <>
      {card.statements.length ? (
        <>
          <Section
            title="Shock card"
            note="Statements by Channel, by whether they bear negatively or positively on the company.">
            <ChannelBalance statements={card.statements} source={source} />
          </Section>
          <Section
            title={`Statements (${card.statements.length})`}
            note="Quoted as filed. The language model typed each statement with the company’s names masked.">
            {card.statements.map((statement) => (
              <StatementView
                key={`${statement.accession}-${statement.quote}`}
                statement={statement}
              />
            ))}
          </Section>
        </>
      ) : (
        <Section title="Shock card">
          <TextRow>No Shock statements were found in the disclosures read so far.</TextRow>
        </Section>
      )}
      {card.figures.length ? (
        <Section
          title="Reported figures"
          note="Each found verbatim in the disclosure; consensus estimates are not shown.">
          {figureRows(card.figures)}
        </Section>
      ) : null}
      {card.guidance.length ? (
        <Section title="Guidance">{guidanceRows(card.guidance)}</Section>
      ) : null}
    </>
  );
}

/** The Source's linked Listed firms, the Event's Targets, as its one-hop graph and as rows with
 * their ranges over the next trading day. */
function TargetSection({ detail, targets }: { detail: Detail; targets: Target[] }) {
  const links = targets.map((target) => target.link);
  const { nodes, legend } = useLinkGraph(links);
  const extent = rangeExtent(
    targets.flatMap((target) => target.ranges),
    [1]
  );
  const symbol = companySymbol(detail.event.company);
  if (!targets.length) {
    return (
      <Section title="Linked companies">
        <TextRow>No listed company is linked to {symbol} at this moment.</TextRow>
      </Section>
    );
  }
  return (
    <Section
      title="Linked companies"
      note={
        `The companies ${symbol}’s Links reach, by filings known at this moment. Their ranges ` +
        'are Baseline ranges from price history alone; Impact ranges for this Event follow ' +
        'once the Predictive track is frozen.'
      }>
      <View>
        <NetworkGraph
          center={detail.event.company}
          line="solid"
          nodes={nodes}
          onPress={(other) => router.push(`/company/${other.cik}`)}
        />
        <GraphLegend items={legend} />
      </View>
      {targets.map((target) => {
        const company = target.link.company!;
        const inner = findRange(target.ranges, 1, 0.8);
        return (
          <Row
            key={linkKey(target.link)}
            leading={<Monogram company={company} />}
            label={companySymbol(company)}
            detail={`${displayName(company)} · ${linkStrength(target.link)}`}
            accessory={
              <View style={styles.target}>
                <Chips>
                  <Chip
                    label={ROLE_NAMES[target.link.role].one}
                    color={ROLE_COLORS[target.link.role]}
                  />
                </Chips>
                <RangeGauge ranges={target.ranges} horizon={1} extent={extent} height={6} />
              </View>
            }
            value={inner ? formatRange(inner) : '–'}
            valueDetail={inner ? 'next day, 80%' : 'no range yet'}
            onPress={() => router.push(`/company/${company.cik}`)}
          />
        );
      })}
    </Section>
  );
}

const styles = StyleSheet.create({
  header: { padding: Spacing.three, gap: Spacing.two },
  target: { gap: Spacing.two },
});
