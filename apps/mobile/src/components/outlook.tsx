import { findRange, horizonName, type Range } from '@disprop/shared';
import { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { RangeFigure } from '@/components/ranges';
import { Segments } from '@/components/segments';
import { Spacing } from '@/constants/theme';

/** The horizons that have ranges, the one chosen among them and its 80% range. */
export function useHorizon(ranges: Range[]) {
  const horizons = [...new Set(ranges.map((range) => range.horizon_days))].sort((a, b) => a - b);
  const [chosen, setHorizon] = useState<number | null>(null);
  const horizon = chosen !== null && horizons.includes(chosen) ? chosen : (horizons[0] ?? 1);
  return { horizons, horizon, setHorizon, inner: findRange(ranges, horizon, 0.8) };
}

/** How far something may move over a chosen horizon, drawn with its ends written out. */
export function OutlookFigure({
  ranges,
  outlook,
  value,
}: {
  ranges: Range[];
  outlook: ReturnType<typeof useHorizon>;
  value?: number | null;
}) {
  const { horizons, horizon, setHorizon } = outlook;
  return (
    <View>
      {horizons.length > 1 ? (
        <View style={styles.horizons}>
          <Segments
            options={horizons.map((days) => ({
              value: days,
              label: days === 1 ? 'Next close' : `${days} trading days`,
              name: horizonName(days),
            }))}
            value={horizon}
            onChange={setHorizon}
          />
        </View>
      ) : null}
      <RangeFigure ranges={ranges} horizon={horizon} value={value} />
    </View>
  );
}

const styles = StyleSheet.create({
  horizons: { paddingHorizontal: Spacing.three, paddingTop: Spacing.three },
});
