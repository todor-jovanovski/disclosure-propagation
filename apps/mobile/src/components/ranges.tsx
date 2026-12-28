import {
  findRange,
  formatMoneyRange,
  formatRange,
  formatReturn,
  type Range,
} from '@disprop/shared';
import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

const INNER = 0.8;
const OUTER = 0.95;

/** The largest move on either side among the ranges over the horizons, of one company or of
 * many: a scale that lets their bars be compared. */
export function rangeExtent(ranges: Range[], horizons: number[] = [1, 5]): number {
  const ends = ranges
    .filter((range) => horizons.includes(range.horizon_days))
    .flatMap((range) => [Math.abs(range.lower), Math.abs(range.upper)]);
  return Math.max(0, ...ends);
}

/** A horizon's 80% range, strong, inside its 95% range, soft, on a track centered on no change and
 * reaching `extent` on each side; with a mark where the Expected impact lies and, once known, a
 * dot at the outcome. */
export function RangeBar({
  ranges,
  horizon,
  extent,
  height = 8,
  realized = null,
}: {
  ranges: Range[];
  horizon: number;
  extent: number;
  height?: number;
  realized?: number | null;
}) {
  const theme = useTheme();
  const inner = findRange(ranges, horizon, INNER);
  const outer = findRange(ranges, horizon, OUTER);
  if (!inner || extent <= 0) return null;
  const at = (value: number) => 50 + (Math.max(-extent, Math.min(extent, value)) / extent) * 50;
  const span = (range: Range) => ({
    left: `${at(range.lower)}%` as const,
    width: `${at(range.upper) - at(range.lower)}%` as const,
  });
  const round = { height, borderRadius: height / 2 };
  return (
    <View
      accessible
      accessibilityLabel={barLabel(inner, outer, realized)}
      style={[styles.bar, { height: height + 6 }]}>
      <View style={[styles.track, round, { backgroundColor: theme.track }]} />
      {outer ? (
        <View style={[styles.fill, round, span(outer), { backgroundColor: theme.range95 }]} />
      ) : null}
      <View style={[styles.fill, round, span(inner), { backgroundColor: theme.range80 }]} />
      <View style={[styles.zero, { height: height + 6, backgroundColor: theme.textTertiary }]} />
      {inner.expected ? (
        <View
          style={[
            styles.expected,
            {
              height,
              left: `${at(inner.expected)}%`,
              backgroundColor: theme.backgroundElement,
            },
          ]}
        />
      ) : null}
      {realized !== null ? (
        <View
          style={[
            styles.realized,
            {
              left: `${at(realized)}%`,
              borderColor: theme.backgroundElement,
              backgroundColor: theme.text,
            },
          ]}
        />
      ) : null}
    </View>
  );
}

function barLabel(inner: Range, outer: Range | undefined, realized: number | null): string {
  return [
    `80% range ${formatRange(inner)}`,
    outer ? `95% range ${formatRange(outer)}` : null,
    inner.expected ? `expected ${formatReturn(inner.expected)}` : null,
    realized !== null ? `came to ${formatReturn(realized)}` : null,
  ]
    .filter(Boolean)
    .join(', ');
}

/** One horizon's range at full width: its bar with its ends written under it, the 80% range's
 * inside the 95% range's. */
export function RangeFigure({
  ranges,
  horizon,
  value,
}: {
  ranges: Range[];
  horizon: number;
  value?: number | null;
}) {
  const inner = findRange(ranges, horizon, INNER);
  const outer = findRange(ranges, horizon, OUTER);
  if (!inner) return null;
  return (
    <View style={styles.figure}>
      <RangeBar
        ranges={ranges}
        horizon={horizon}
        extent={rangeExtent(ranges, [horizon])}
        height={14}
      />
      <View style={styles.legend}>
        <Key color="range80" title="4 in 5" range={inner} value={value} />
        {outer ? <Key color="range95" title="19 in 20" range={outer} value={value} /> : null}
      </View>
    </View>
  );
}

function Key({
  color,
  title,
  range,
  value,
}: {
  color: 'range80' | 'range95';
  title: string;
  range: Range;
  value?: number | null;
}) {
  const theme = useTheme();
  return (
    <View style={styles.key}>
      <View style={[styles.swatch, { backgroundColor: theme[color] }]} />
      <View>
        <ThemedText type="caption" themeColor="textSecondary">
          {title}
        </ThemedText>
        <ThemedText type="value">{formatRange(range)}</ThemedText>
        {value ? (
          <ThemedText type="caption" themeColor="textSecondary" numeric>
            {formatMoneyRange(range, value)}
          </ThemedText>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  bar: { width: '100%', justifyContent: 'center' },
  track: { position: 'absolute', left: 0, right: 0 },
  fill: { position: 'absolute' },
  zero: { position: 'absolute', left: '50%', width: 1.5, marginLeft: -0.75 },
  expected: { position: 'absolute', width: 3, marginLeft: -1.5, borderRadius: 1.5 },
  realized: {
    position: 'absolute',
    width: 14,
    height: 14,
    marginLeft: -7,
    borderRadius: 7,
    borderWidth: 2.5,
  },
  figure: { gap: Spacing.two + Spacing.one, padding: Spacing.three },
  legend: { flexDirection: 'row', gap: Spacing.four },
  key: { flex: 1, flexDirection: 'row', gap: Spacing.two },
  swatch: { width: 10, height: 10, borderRadius: 3, marginTop: 4 },
});
