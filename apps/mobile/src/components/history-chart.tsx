import { formatDate, formatReturn, formatShortDate, type Range } from '@disprop/shared';
import { useState } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { LineChart } from '@/components/line-chart';
import { Segments } from '@/components/segments';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';

export const SPANS = [
  { label: '1M', sessions: 21, name: 'a month' },
  { label: '3M', sessions: 63, name: '3 months' },
  { label: '6M', sessions: 126, name: '6 months' },
  { label: '1Y', sessions: 252, name: 'a year' },
  { label: '5Y', sessions: 1260, name: '5 years' },
] as const;
export type Span = (typeof SPANS)[number];
export const DEFAULT_SPAN: Span = SPANS[3];

export type Point = { session: string; value: number };

/** Why a history shows no chart: its error, or that it has no points; null while it loads. */
export function unavailable(
  error: Error | null,
  points: readonly unknown[] | undefined,
  note?: string | null
): string | null {
  if (error) return error.message;
  if (!points || points.length) return null;
  return note ?? 'No price history at this moment.';
}

/** A value as of the latest close with its history over a chosen span: the headline follows the
 * finger along the chart, and the next sessions' ranges stand after the line. */
export function HistoryChart({
  value,
  session,
  points,
  ranges,
  span,
  onSpan,
  format,
  unavailable,
}: {
  value: number;
  session: string | null;
  points: Point[] | undefined;
  ranges: Range[];
  span: Span;
  onSpan: (span: Span) => void;
  format: (value: number) => string;
  unavailable?: string | null;
}) {
  const [picked, setPicked] = useState<number | null>(null);
  const shown = picked !== null && points ? points[picked] : null;
  const first = points?.[0];
  const change = first && first.value ? (shown?.value ?? value) / first.value - 1 : null;
  const since =
    first && points!.length < span.sessions
      ? `since ${formatShortDate(first.session)}`
      : `over ${span.name}`;
  const subline = shown
    ? formatDate(shown.session)
    : session
      ? `At the close of ${formatDate(session)}`
      : null;
  return (
    <View style={styles.history}>
      <View style={styles.headline}>
        <ThemedText type="display">{format(shown?.value ?? value)}</ThemedText>
        {change !== null ? (
          <ThemedText
            type="smallStrong"
            numeric
            themeColor={change > 0 ? 'upside' : change < 0 ? 'downside' : 'textSecondary'}>
            {formatReturn(change)} {shown ? `since ${formatShortDate(first!.session)}` : since}
          </ThemedText>
        ) : null}
        {subline ? (
          <ThemedText type="caption" themeColor="textSecondary">
            {subline}
          </ThemedText>
        ) : null}
      </View>
      {points?.length ? (
        <LineChart
          values={points.map((point) => point.value)}
          ranges={ranges}
          label={`History ${since}${change === null ? '' : `, ${formatReturn(change)}`}`}
          onPick={setPicked}
        />
      ) : (
        <View style={styles.placeholder}>
          {unavailable ? (
            <ThemedText type="caption" themeColor="textSecondary">
              {unavailable}
            </ThemedText>
          ) : (
            <ActivityIndicator />
          )}
        </View>
      )}
      <View style={styles.spans}>
        <Segments
          options={SPANS.map((option) => ({
            value: option.label,
            label: option.label,
            name: option.name,
          }))}
          value={span.label}
          onChange={(label) => onSpan(SPANS.find((option) => option.label === label)!)}
        />
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  history: { paddingVertical: Spacing.three, gap: Spacing.three },
  headline: { paddingHorizontal: Spacing.three, gap: Spacing.half },
  placeholder: { height: 180, alignItems: 'center', justifyContent: 'center' },
  spans: { paddingHorizontal: Spacing.three },
});
