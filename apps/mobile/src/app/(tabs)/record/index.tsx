import {
  coverageSentence,
  formatCount,
  formatWeight,
  type Coverage,
  type components,
} from '@disprop/shared';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { useTrackRecord } from '@/api/hooks';
import { Answer } from '@/components/answer';
import { AsOfBanner } from '@/components/as-of-banner';
import { CoverageChart } from '@/components/coverage-chart';
import { QueryState } from '@/components/query-state';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { Segments } from '@/components/segments';
import { ThemedText } from '@/components/themed-text';
import { Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

type Record = components['schemas']['TrackRecord'];

const OVERALL = ['All companies', 'All forecasts'];
// The part of the scale a group's bar shows on either side of the promise.
const REACH = 0.1;

/** The Track record: how often the ranges the app showed have held, against what they promise. */
export default function RecordScreen() {
  const record = useTrackRecord();
  return (
    <Screen onRefresh={() => record.refetch()}>
      <AsOfBanner />
      <QueryState query={record}>{(data) => <RecordSections record={data} />}</QueryState>
    </Screen>
  );
}

/** What a coverage is of: the sessions a Baseline range spans, or what was forecast. */
const KINDS: { [outcome in Coverage['outcome']]: string } = {
  return: '',
  source_reaction: 'Own reaction',
  transfer: 'Linked reaction',
  drift_5: '5 days after',
  drift_20: '20 days after',
};
const kindOf = (group: Coverage) =>
  group.outcome === 'return'
    ? group.horizon_days === 1
      ? 'Next close'
      : `${group.horizon_days} days`
    : KINDS[group.outcome];

function RecordSections({ record }: { record: Record }) {
  // The kind most ranges have ended for comes first.
  const ended = (one: string) =>
    Math.max(...record.groups.filter((group) => kindOf(group) === one).map(({ ranges }) => ranges));
  const kinds = [...new Set(record.groups.map(kindOf))].sort((a, b) => ended(b) - ended(a));
  // A replay can move to a moment that has other kinds than the one chosen before.
  const [chosen, setChosen] = useState<string | null>(null);
  const kind = chosen !== null && kinds.includes(chosen) ? chosen : kinds[0];
  const [nominal, setNominal] = useState(0.8);
  const shown = record.groups.filter(
    (group) => kindOf(group) === kind && Math.abs(group.nominal - nominal) < 1e-9
  );
  const overall = shown.find((group) => OVERALL.includes(group.group));
  const parts = shown.filter((group) => group !== overall);
  const first = record.groups.find(
    (group) =>
      kindOf(group) === kinds[0] &&
      OVERALL.includes(group.group) &&
      Math.abs(group.nominal - 0.8) < 1e-9
  );
  if (record.note || !first) {
    return <Answer>{record.note ?? 'No range has ended yet, so there is no record.'}</Answer>;
  }
  return (
    <>
      <Answer
        detail={
          'A range that promises four in five should hold four times in five. Holding less often ' +
          'means it was too sure of itself; holding more often means it was too wide to be useful.'
        }>
        {recordAnswer(first)}
      </Answer>
      {record.history.length > 1 ? (
        <Section
          title="Over time"
          lead="The share of 80% ranges that held, over the year to each month.">
          <CoverageChart points={record.history} nominal={0.8} />
        </Section>
      ) : null}
      <Section
        title="Where it holds"
        lead={overall ? coverageSentence(overall) : null}
        note={
          record.kind === 'baseline'
            ? 'Baseline ranges over the past year, on days without the company’s own Events, which ' +
              'is what they are made for.'
            : 'Forecasts whose outcome became known over the past year.'
        }>
        <View style={styles.controls}>
          {kinds.length > 1 ? (
            <Segments
              options={kinds.map((one) => ({ value: one, label: one }))}
              value={kind}
              onChange={setChosen}
            />
          ) : null}
          <Segments
            options={[
              { value: 0.8, label: '4 in 5', name: '80% ranges' },
              { value: 0.95, label: '19 in 20', name: '95% ranges' },
            ]}
            value={nominal}
            onChange={setNominal}
          />
          <ScaleLegend />
        </View>
        {parts.map((group) => (
          <GroupRow key={group.group} group={group} />
        ))}
      </Section>
      <Section
        title="Written down first"
        note="Each live forecast is written to a log before its outcome exists, and the log’s hash is published daily, so no forecast can be changed afterwards.">
        {record.logged ? (
          <>
            <Row label="Live forecasts logged" value={formatCount(record.logged)} />
            <Row label="Outcomes known since" value={formatCount(record.resolved)} />
          </>
        ) : (
          <TextRow>
            No live forecast has been logged yet. They start once the forecasting models have been
            evaluated.
          </TextRow>
        )}
      </Section>
    </>
  );
}

function recordAnswer(overall: Coverage): string {
  if (overall.coverage === null) return 'Too few ranges have ended to say how often they hold.';
  const gap = overall.coverage - overall.nominal;
  const held = `${(overall.coverage * 100).toFixed(1)}%`;
  const verdict =
    Math.abs(gap) < 0.02
      ? 'as often as they promise'
      : gap < 0
        ? 'less often than they promise'
        : 'more often than they promise';
  return `The past year’s ranges held ${held} of the time, ${verdict}.`;
}

/** A part of the ranges with how far its coverage lies from the promise, the mark in the middle. */
function GroupRow({ group }: { group: Coverage }) {
  const theme = useTheme();
  const gap = group.coverage === null ? null : group.coverage - group.nominal;
  const at = gap === null ? 50 : 50 + (Math.max(-REACH, Math.min(REACH, gap)) / REACH) * 50;
  return (
    <Row
      label={group.group}
      detail={`${formatCount(group.ranges)} ended`}
      value={group.coverage === null ? 'Too few' : `${(group.coverage * 100).toFixed(1)}%`}
      valueDetail={`${formatWeight(group.nominal)} promised`}
      below={
        gap === null ? undefined : (
          <View style={styles.scale}>
            <View style={[styles.line, { backgroundColor: theme.track }]} />
            <View style={[styles.promise, { backgroundColor: theme.textTertiary }]} />
            <View
              style={[
                styles.held,
                {
                  left: `${at}%`,
                  backgroundColor: theme.range80,
                  borderColor: theme.backgroundElement,
                },
              ]}
            />
          </View>
        )
      }
    />
  );
}

/** What the two sides of the rows' scale mean, once for all of them. */
function ScaleLegend() {
  return (
    <View style={styles.legend}>
      <ThemedText type="caption" themeColor="textSecondary">
        Too sure
      </ThemedText>
      <ThemedText type="caption" themeColor="textSecondary">
        As promised
      </ThemedText>
      <ThemedText type="caption" themeColor="textSecondary">
        Too wide
      </ThemedText>
    </View>
  );
}

const styles = StyleSheet.create({
  controls: { padding: Spacing.three, gap: Spacing.two },
  scale: { height: 14, justifyContent: 'center' },
  line: { height: 6, borderRadius: Radius.pill },
  promise: { position: 'absolute', left: '50%', width: 1.5, height: 14, marginLeft: -0.75 },
  held: {
    position: 'absolute',
    width: 14,
    height: 14,
    marginLeft: -7,
    borderRadius: 7,
    borderWidth: 2.5,
  },
  legend: { flexDirection: 'row', justifyContent: 'space-between', paddingTop: Spacing.two },
});
