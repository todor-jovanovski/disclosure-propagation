import { formatShortDate, type components } from '@disprop/shared';
import { Canvas, Circle, DashPathEffect, Line, Path, Skia, vec } from '@shopify/react-native-skia';
import { useState } from 'react';
import { StyleSheet, View, type LayoutChangeEvent } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

type Point = components['schemas']['CoveragePoint'];

const HEIGHT = 150;
const PAD = 8;
// The least the axis shows on either side of the promise, so that small wobbles look small.
const SPREAD = 0.06;

/** How often ranges held over the year to each month's end, against what they promise, a dashed
 * line; the distance between the two is what the chart is for. */
export function CoverageChart({ points, nominal }: { points: Point[]; nominal: number }) {
  const theme = useTheme();
  const [width, setWidth] = useState(0);
  if (points.length < 2) return null;
  const values = points.map((point) => point.coverage);
  const reach = Math.max(SPREAD, ...values.map((value) => Math.abs(value - nominal) * 1.15));
  const x = (index: number) => PAD + (index / (points.length - 1)) * (width - 2 * PAD);
  const y = (value: number) => PAD + ((nominal + reach - value) / (2 * reach)) * (HEIGHT - 2 * PAD);
  const line = Skia.PathBuilder.Make();
  values.forEach((value, index) =>
    index === 0 ? line.moveTo(x(index), y(value)) : line.lineTo(x(index), y(value))
  );
  const last = points.length - 1;
  const percent = (value: number) => `${Math.round(value * 100)}%`;
  const month = (point: Point) =>
    `${formatShortDate(point.month).split(' ')[0]} ${point.month.slice(0, 4)}`;
  return (
    <View
      accessible
      accessibilityRole="image"
      accessibilityLabel={`From ${month(points[0])} to ${month(points[last])}, between ${percent(Math.min(...values))} and ${percent(Math.max(...values))} held, ${percent(nominal)} promised`}
      style={styles.chart}>
      <View style={styles.axis}>
        <ThemedText type="caption" themeColor="textSecondary" numeric>
          {percent(nominal + reach)}
        </ThemedText>
        <ThemedText type="caption" themeColor="text" numeric>
          {percent(nominal)}
        </ThemedText>
        <ThemedText type="caption" themeColor="textSecondary" numeric>
          {percent(nominal - reach)}
        </ThemedText>
      </View>
      <View style={styles.plot}>
        <View
          style={styles.canvas}
          onLayout={(event: LayoutChangeEvent) => setWidth(event.nativeEvent.layout.width)}>
          {width > 0 ? (
            <Canvas style={{ width, height: HEIGHT }}>
              <Line
                p1={vec(0, y(nominal))}
                p2={vec(width, y(nominal))}
                color={theme.textTertiary}
                strokeWidth={1.5}>
                <DashPathEffect intervals={[5, 4]} />
              </Line>
              <Path
                path={line.detach()}
                style="stroke"
                strokeWidth={2.5}
                strokeJoin="round"
                strokeCap="round"
                color={theme.range80}
              />
              <Circle cx={x(last)} cy={y(values[last])} r={4.5} color={theme.range80} />
            </Canvas>
          ) : null}
        </View>
        <View style={styles.months}>
          <ThemedText type="caption" themeColor="textSecondary">
            {month(points[0])}
          </ThemedText>
          <ThemedText type="caption" themeColor="textSecondary">
            {month(points[last])}
          </ThemedText>
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  chart: { flexDirection: 'row', gap: Spacing.two, padding: Spacing.three },
  axis: { height: HEIGHT, justifyContent: 'space-between', alignItems: 'flex-end' },
  plot: { flex: 1, gap: Spacing.one },
  canvas: { height: HEIGHT },
  months: { flexDirection: 'row', justifyContent: 'space-between' },
});
