import { findRange, formatMoneyRange, formatRange, horizonName, type Range } from '@disprop/shared';
import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

const INNER = 0.8;
const OUTER = 0.95;

/** The largest move on either side among the ranges over the horizons, of one company or of
 * many: a scale that lets their gauges be compared. */
export function rangeExtent(ranges: Range[], horizons: number[] = [1, 5]): number {
  const ends = ranges
    .filter((range) => horizons.includes(range.horizon_days))
    .flatMap((range) => [Math.abs(range.lower), Math.abs(range.upper)]);
  return Math.max(0, ...ends);
}

/** A horizon's 80% range, strong, over its 95% stress range, soft, on a track centered on no
 * change and reaching `extent` on each side. */
export function RangeGauge({
  ranges,
  horizon,
  extent,
  height = 8,
}: {
  ranges: Range[];
  horizon: number;
  extent: number;
  height?: number;
}) {
  const theme = useTheme();
  const inner = findRange(ranges, horizon, INNER);
  const outer = findRange(ranges, horizon, OUTER);
  if (!inner || extent <= 0) return null;
  const span = (range: Range) => ({
    left: `${50 + (range.lower / extent) * 50}%` as const,
    width: `${((range.upper - range.lower) / extent) * 50}%` as const,
  });
  return (
    <View
      accessible={false}
      style={[styles.track, { height, borderRadius: height / 2, backgroundColor: theme.track }]}>
      {outer ? (
        <View
          style={[
            styles.fill,
            span(outer),
            { borderRadius: height / 2, backgroundColor: theme.range95 },
          ]}
        />
      ) : null}
      <View
        style={[
          styles.fill,
          span(inner),
          { borderRadius: height / 2, backgroundColor: theme.range80 },
        ]}
      />
      <View style={[styles.zero, { backgroundColor: theme.backgroundElement }]} />
    </View>
  );
}

/** The ranges over each horizon side by side: the 80% range as a return and, given a value, in
 * money, then the 95% stress range, on gauges drawn to one scale. */
export function RangeStats({
  ranges,
  value,
  horizons = [1, 5],
}: {
  ranges: Range[];
  value?: number | null;
  horizons?: number[];
}) {
  const extent = rangeExtent(ranges, horizons);
  const shown = horizons.filter((horizon) => findRange(ranges, horizon, INNER));
  if (!shown.length) return null;
  return (
    <View style={styles.stats}>
      {shown.map((horizon) => {
        const inner = findRange(ranges, horizon, INNER)!;
        const outer = findRange(ranges, horizon, OUTER);
        return (
          <View key={horizon} style={styles.stat}>
            <ThemedText type="caption" themeColor="textSecondary">
              {capitalized(horizonName(horizon))}
            </ThemedText>
            <View style={styles.figures}>
              <ThemedText type="value">{formatRange(inner)}</ThemedText>
              {value ? (
                <ThemedText type="small" themeColor="textSecondary" numeric>
                  {formatMoneyRange(inner, value)}
                </ThemedText>
              ) : null}
            </View>
            <RangeGauge ranges={ranges} horizon={horizon} extent={extent} />
            {outer ? (
              <ThemedText type="caption" themeColor="textSecondary" numeric>
                95%: {formatRange(outer)}
                {value ? ` · ${formatMoneyRange(outer, value)}` : ''}
              </ThemedText>
            ) : null}
          </View>
        );
      })}
    </View>
  );
}

function capitalized(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const styles = StyleSheet.create({
  track: { width: '100%', overflow: 'hidden', justifyContent: 'center' },
  fill: { position: 'absolute', top: 0, bottom: 0 },
  zero: { position: 'absolute', left: '50%', width: 2, marginLeft: -1, top: 0, bottom: 0 },
  stats: { flexDirection: 'row', gap: Spacing.four, padding: Spacing.three },
  stat: { flex: 1, gap: Spacing.one + Spacing.half },
  figures: { flexDirection: 'row', alignItems: 'baseline', gap: Spacing.two, flexWrap: 'wrap' },
});
