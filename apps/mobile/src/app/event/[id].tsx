import {
  MATERIAL_KIND_NAMES,
  RELEASE_KIND_NAMES,
  ROLE_NAMES,
  cardSentence,
  companySymbol,
  consensusText,
  shortName,
  eventSentence,
  findRange,
  forecastRange,
  formatMoment,
  formatRange,
  formatReturn,
  linkStrength,
  type Company,
  type Forecast,
  type Range,
  type components,
} from '@disprop/shared';
import { Stack, router, useLocalSearchParams } from 'expo-router';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { useOpened } from '@/ambient/use-opened';
import { useEvent, usePortfolio } from '@/api/hooks';
import { Answer } from '@/components/answer';
import { AsOfBanner } from '@/components/as-of-banner';
import { Chip, Chips } from '@/components/chip';
import { ForecastView, forecastExtent } from '@/components/forecast-view';
import { HEADLINES_NOTE, headlineRows } from '@/components/headline-rows';
import { ROLE_COLORS, linkKey, useLinkGraph } from '@/components/link-rows';
import { Monogram } from '@/components/monogram';
import { GraphLegend, NetworkGraph } from '@/components/network-graph';
import { partnerRows } from '@/components/partner-rows';
import { QueryState } from '@/components/query-state';
import { RangeBar, rangeExtent } from '@/components/ranges';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ChannelBalance, StatementView, figureRows, guidanceRows } from '@/components/shock-card';
import { Timeline } from '@/components/timeline';
import { Spacing } from '@/constants/theme';
import { timeline } from '@/events/timeline';

type Detail = components['schemas']['EventDetail'];
type Card = components['schemas']['ShockCard'];
type Target = components['schemas']['Target'];

// Statements shown before "Show all", the weightiest first.
const STATEMENTS_SHOWN = 3;
const MAGNITUDES = ['major', 'moderate', 'minor'];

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
  const { company } = event;
  const name = shortName(company);
  const said = card ? cardSentence(name, card.statements) : null;
  return (
    <>
      <Stack.Screen options={{ title: companySymbol(company) }} />
      <Answer detail={`Filed ${formatMoment(event.first_accepted_at)}`}>
        {said ?? eventSentence(name, event)}
      </Answer>
      <Section>
        <Row
          leading={<Monogram company={company} />}
          label={name}
          accessory={
            <Chips>
              {event.event_class === 'earnings' ? (
                <Chip
                  label={card?.release_kind ? RELEASE_KIND_NAMES[card.release_kind] : 'Results'}
                  color="earnings"
                />
              ) : null}
              {event.material_kinds.map((kind) => (
                <Chip key={kind} label={MATERIAL_KIND_NAMES[kind] ?? kind} color="material" />
              ))}
            </Chips>
          }
          onPress={() => router.push(`/company/${company.cik}`)}
        />
      </Section>
      <HoldingsReached detail={detail} />
      {card ? (
        <ShockCardSections card={card} detail={detail} />
      ) : (
        <Section title="What it says">
          <TextRow>
            The disclosure’s claims appear here, each with the sentence that states it, once the
            language model has read it.
          </TextRow>
        </Section>
      )}
      {detail.forecasts.length ? (
        <Section
          title={`How far ${companySymbol(company)} may move`}
          lead="Against the market, as forecast at each moment."
          note="The dot is what came of it, once known. Forecasts are research outputs, not advice.">
          {detail.forecasts.map((forecast) => (
            <ForecastView
              key={`${forecast.moment}-${forecast.outcome}`}
              forecast={forecast}
              extent={forecastExtent(detail.forecasts)}
            />
          ))}
        </Section>
      ) : null}
      {detail.targets ? <TargetSection detail={detail} targets={detail.targets} /> : null}
      <Section
        title="How it unfolded"
        note="Filings open on EDGAR. Day 0 is the first session that could react to the disclosure.">
        <Timeline steps={timeline(event)} />
      </Section>
      {detail.headlines.length ? (
        <Section
          title="Headlines around it"
          note={`From the close before the Announcement window through its close. ${HEADLINES_NOTE}`}>
          {headlineRows(detail.headlines)}
        </Section>
      ) : null}
      {detail.moves_with.length ? (
        <Section
          title={`Stocks that move like ${companySymbol(company)}`}
          lead="A correlation of daily returns: it says nothing of how this disclosure spreads.">
          {partnerRows(detail.moves_with)}
        </Section>
      ) : null}
    </>
  );
}

/** What of the user's an Event reaches: the Source itself when held, and each holding linked to it,
 * with the latest forecast for it or, without one, its Baseline range. */
function HoldingsReached({ detail }: { detail: Detail }) {
  const portfolio = usePortfolio();
  const held = new Map(
    (portfolio.data?.entries ?? [])
      .filter((entry) => entry.relation === 'holding')
      .map((entry) => [entry.company.cik, entry])
  );
  const { company } = detail.event;
  const own = held.get(company.cik);
  const reached: Reached[] = [
    ...(own
      ? [{ company, how: 'You hold it', ranges: own.ranges, forecast: latest(detail.forecasts) }]
      : []),
    ...(detail.targets ?? [])
      .filter((target) => target.link.company && held.has(target.link.company.cik))
      .map((target) => ({
        company: target.link.company!,
        how: `${ROLE_NAMES[target.link.role].one} of ${companySymbol(company)}`,
        ranges: target.ranges,
        forecast: latest(target.forecasts),
      })),
  ];
  if (!reached.length) return null;
  const forecast = reached.some((one) => one.forecast);
  const extent = Math.max(...reached.map((one) => rangeExtent(shownRanges(one), [1, 5, 20])));
  return (
    <Section
      title="What it may do to you"
      note={
        forecast
          ? 'Moves against the market. The light mark is what is expected.'
          : 'Baseline ranges for an ordinary day, from price history alone; this Event can move ' +
            'them further. Forecasts for the Event itself follow once the models are evaluated.'
      }>
      {reached.map((one) => {
        const [inner] = shownRanges(one);
        return (
          <Row
            key={`${one.company.cik}-${one.how}`}
            leading={<Monogram company={one.company} />}
            label={shortName(one.company)}
            detail={one.how}
            value={inner ? formatRange(inner) : 'No range yet'}
            valueDetail={
              one.forecast ? `${formatReturn(one.forecast.expected)} expected` : 'by the next close'
            }
            below={
              inner ? (
                <RangeBar
                  ranges={shownRanges(one)}
                  horizon={inner.horizon_days}
                  extent={extent}
                  height={8}
                  realized={one.forecast?.realized ?? null}
                />
              ) : undefined
            }
            onPress={() => router.push(`/company/${one.company.cik}`)}
          />
        );
      })}
    </Section>
  );
}

type Reached = { company: Company; how: string; ranges: Range[]; forecast: Forecast | null };

/** The latest forecast made for a firm, which knows the most. */
function latest(forecasts: Forecast[]): Forecast | null {
  return forecasts.length ? forecasts[forecasts.length - 1] : null;
}

/** The 80% and 95% ranges shown for a firm: its forecast's, else its Baseline ranges. */
function shownRanges({ ranges, forecast }: Pick<Reached, 'ranges' | 'forecast'>): Range[] {
  if (forecast) return [forecastRange(forecast), forecastRange(forecast, 0.95)];
  return [findRange(ranges, 1, 0.8), findRange(ranges, 1, 0.95)].filter(
    (range) => range !== undefined
  );
}

/** The Shock card: its statements' Channels at a glance, the weightiest statements with their
 * quotes, then the Reported figures beside what analysts expected, and guidance. */
function ShockCardSections({ card, detail }: { card: Card; detail: Detail }) {
  const [all, setAll] = useState(false);
  const ordered = [...card.statements].sort(
    (a, b) => MAGNITUDES.indexOf(a.magnitude) - MAGNITUDES.indexOf(b.magnitude)
  );
  const shown = all ? ordered : ordered.slice(0, STATEMENTS_SHOWN);
  const expected = consensusText(detail.consensus);
  return (
    <>
      <Section
        title="What it says"
        action={
          ordered.length > shown.length
            ? { title: `Show all ${ordered.length}`, onPress: () => setAll(true) }
            : undefined
        }
        note={
          ordered.length
            ? 'Quoted as filed. The language model typed each claim with the company’s names hidden from it.'
            : null
        }>
        {ordered.length ? (
          <ChannelBalance
            statements={card.statements}
            source={companySymbol(detail.event.company)}
          />
        ) : (
          <TextRow>No claim about its business was found in the disclosures read so far.</TextRow>
        )}
        {shown.map((statement) => (
          <StatementView key={`${statement.accession}-${statement.quote}`} statement={statement} />
        ))}
      </Section>
      {card.figures.length ? (
        <Section
          title="What it reported"
          lead={expected ? `Analysts expected ${expected}.` : null}
          note="Each figure is found word for word in the disclosure.">
          {figureRows(card.figures)}
        </Section>
      ) : null}
      {card.guidance.length ? (
        <Section title="What it expects">{guidanceRows(card.guidance)}</Section>
      ) : null}
    </>
  );
}

/** The Source's linked Listed firms, the Event's Targets, as its one-hop graph and as rows with
 * the latest forecast for each or, without one, its Baseline range. */
function TargetSection({ detail, targets }: { detail: Detail; targets: Target[] }) {
  const { nodes, legend } = useLinkGraph(targets.map((target) => target.link));
  const symbol = companySymbol(detail.event.company);
  if (!targets.length) {
    return (
      <Section title="Who it can reach">
        <TextRow>No listed company is linked to {symbol} at this moment.</TextRow>
      </Section>
    );
  }
  const rows = targets.map((target) => ({
    target,
    forecast: latest(target.forecasts),
    ranges: shownRanges({ ranges: target.ranges, forecast: latest(target.forecasts) }),
  }));
  const extent = Math.max(...rows.map((row) => rangeExtent(row.ranges, [1, 5, 20])));
  const forecast = rows.some((row) => row.forecast);
  return (
    <Section
      title="Who it can reach"
      lead={`The companies filings link to ${symbol}, as known at this moment.`}
      note={
        forecast
          ? 'Moves against the market. The dot is what came of it, once known.'
          : 'Baseline ranges for an ordinary day, from price history alone.'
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
      {rows.map(({ target, forecast: made, ranges }) => {
        const company = target.link.company!;
        const [inner] = ranges;
        return (
          <Row
            key={linkKey(target.link)}
            leading={<Monogram company={company} />}
            label={shortName(company)}
            detail={linkStrength(target.link)}
            accessory={
              <Chips>
                <Chip
                  label={ROLE_NAMES[target.link.role].one}
                  color={ROLE_COLORS[target.link.role]}
                />
              </Chips>
            }
            value={inner ? formatRange(inner) : 'No range yet'}
            valueDetail={
              made ? `${formatReturn(made.expected)} expected` : inner ? 'by the next close' : ''
            }
            below={
              inner ? (
                <View style={styles.bar}>
                  <RangeBar
                    ranges={ranges}
                    horizon={inner.horizon_days}
                    extent={extent}
                    height={6}
                    realized={made?.realized ?? null}
                  />
                </View>
              ) : undefined
            }
            onPress={() => router.push(`/company/${company.cik}`)}
          />
        );
      })}
    </Section>
  );
}

const styles = StyleSheet.create({
  bar: { paddingTop: Spacing.half },
});
