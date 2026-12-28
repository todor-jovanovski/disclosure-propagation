import { findRange, type Range } from '@disprop/shared';
import {
  Canvas,
  Circle,
  DashPathEffect,
  Line,
  LinearGradient,
  Path,
  Skia,
  vec,
} from '@shopify/react-native-skia';
import { useState } from 'react';
import { View, type GestureResponderEvent, type LayoutChangeEvent } from 'react-native';

import { useTheme } from '@/hooks/use-theme';

const PAD = 10;
// The zone right of the line where the next sessions' ranges fan out, at most this wide.
const ZONE = 96;
const HORIZONS = [1, 5];
const LAST_HORIZON = HORIZONS[HORIZONS.length - 1];

/** A value over past sessions as a line, and with `ranges`, the 80% and, lighter, 95% ranges over
 * the next sessions fanning out from the latest value, with a tick at each horizon. Touching the
 * chart picks the session under the finger. */
export function LineChart({
  values,
  ranges = [],
  height = 190,
  label,
  onPick,
}: {
  values: number[];
  // What the chart shows, for those who hear it.
  label?: string;
  ranges?: Range[];
  height?: number;
  onPick?: (index: number | null) => void;
}) {
  const theme = useTheme();
  const [width, setWidth] = useState(0);
  const [picked, setPicked] = useState<number | null>(null);
  const last = values.length - 1;
  const latest = values[last];
  const horizons = HORIZONS.filter((horizon) => findRange(ranges, horizon, 0.8));

  const ends = horizons.flatMap((horizon) => {
    const range = findRange(ranges, horizon, 0.95) ?? findRange(ranges, horizon, 0.8)!;
    return [latest * (1 + range.lower), latest * (1 + range.upper)];
  });
  const low = Math.min(...values, ...ends);
  const high = Math.max(...values, ...ends);
  const spread = high - low || Math.abs(high) || 1;
  const zone = horizons.length ? Math.min(ZONE, width * 0.24) : 0;
  const right = width - zone - PAD;
  const x = (index: number) => (last > 0 ? PAD + (index / last) * (right - PAD) : right);
  const y = (value: number) => PAD + ((high - value) / spread) * (height - 2 * PAD);
  // Sessions ahead stand to scale within the zone, the last horizon at its right edge.
  const ahead = (horizon: number) =>
    x(last) + ((width - PAD / 2 - x(last)) * horizon) / LAST_HORIZON;

  const pick = (event: GestureResponderEvent) => {
    if (last < 1) return;
    const position = (event.nativeEvent.locationX - PAD) / (right - PAD);
    const index = Math.round(Math.min(Math.max(position, 0), 1) * last);
    if (index !== picked) {
      setPicked(index);
      onPick?.(index);
    }
  };
  const release = () => {
    setPicked(null);
    onPick?.(null);
  };

  if (!values.length) return <View style={{ height }} />;
  const line = Skia.PathBuilder.Make();
  values.forEach((value, index) =>
    index === 0 ? line.moveTo(x(index), y(value)) : line.lineTo(x(index), y(value))
  );
  const linePath = line.detach();
  const area = Skia.PathBuilder.MakeFromPath(linePath)
    .lineTo(x(last), height)
    .lineTo(x(0), height)
    .close()
    .detach();
  const fans = [0.95, 0.8].flatMap((coverage) => {
    const steps = horizons.flatMap((horizon) => {
      const range = findRange(ranges, horizon, coverage);
      return range ? [{ horizon, range }] : [];
    });
    if (!steps.length) return [];
    const fan = Skia.PathBuilder.Make().moveTo(x(last), y(latest));
    for (const { horizon, range } of steps)
      fan.lineTo(ahead(horizon), y(latest * (1 + range.upper)));
    for (const { horizon, range } of [...steps].reverse()) {
      fan.lineTo(ahead(horizon), y(latest * (1 + range.lower)));
    }
    return [{ coverage, path: fan.close().detach() }];
  });

  return (
    <View
      accessible
      accessibilityRole="image"
      accessibilityLabel={label}
      style={{ height }}
      onLayout={(event: LayoutChangeEvent) => setWidth(event.nativeEvent.layout.width)}
      onStartShouldSetResponder={() => true}
      onResponderGrant={pick}
      onResponderMove={pick}
      onResponderRelease={release}
      onResponderTerminate={release}>
      {width > 0 ? (
        <Canvas style={{ width, height }}>
          <Path path={area}>
            <LinearGradient
              start={vec(0, 0)}
              end={vec(0, height)}
              colors={[`${theme.accent}22`, `${theme.accent}00`]}
            />
          </Path>
          {fans.map(({ coverage, path }) => (
            <Path
              key={coverage}
              path={path}
              color={coverage === 0.8 ? `${theme.range80}AA` : theme.range95}
            />
          ))}
          {horizons.map((horizon) => {
            const outer = findRange(ranges, horizon, 0.95) ?? findRange(ranges, horizon, 0.8)!;
            return (
              <Line
                key={horizon}
                p1={vec(ahead(horizon), y(latest * (1 + outer.upper)))}
                p2={vec(ahead(horizon), y(latest * (1 + outer.lower)))}
                color={theme.range80}
                strokeWidth={1.5}
                strokeCap="round"
              />
            );
          })}
          {horizons.length ? (
            <Line
              p1={vec(x(last), y(latest))}
              p2={vec(width - PAD / 2, y(latest))}
              color={theme.textTertiary}
              strokeWidth={1}>
              <DashPathEffect intervals={[3, 3]} />
            </Line>
          ) : null}
          <Path
            path={linePath}
            style="stroke"
            strokeWidth={2}
            strokeJoin="round"
            strokeCap="round"
            color={theme.accent}
          />
          <Circle cx={x(last)} cy={y(latest)} r={3.5} color={theme.accent} />
          {picked !== null ? (
            <>
              <Line
                p1={vec(x(picked), 0)}
                p2={vec(x(picked), height)}
                color={theme.textTertiary}
                strokeWidth={1}
              />
              <Circle cx={x(picked)} cy={y(values[picked])} r={5} color={theme.accent} />
              <Circle
                cx={x(picked)}
                cy={y(values[picked])}
                r={2.5}
                color={theme.backgroundElement}
              />
            </>
          ) : null}
        </Canvas>
      ) : null}
    </View>
  );
}
