import {
  forecastHeld,
  forecastRange,
  formatCount,
  formatMoment,
  formatRange,
  formatReturn,
  formatWeight,
  momentName,
  namedDrivers,
  outcomeName,
  type Forecast,
} from '@disprop/shared';
import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { BalanceRow } from '@/components/balance';
import { RangeBar } from '@/components/ranges';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';

/** The largest move any of the forecasts reaches, so that their bars share one scale. */
export function forecastExtent(forecasts: Forecast[]): number {
  return Math.max(
    0,
    ...forecasts.flatMap((forecast) => [
      Math.abs(forecast.lower_95),
      Math.abs(forecast.upper_95),
      Math.abs(forecast.realized ?? 0),
    ])
  );
}

/** A forecast: what is expected, the range around it, what came of it once known, how often such
 * ranges have held, and, when asked, what moved it. */
export function ForecastView({ forecast, extent }: { forecast: Forecast; extent: number }) {
  const [open, setOpen] = useState(false);
  const inner = forecastRange(forecast);
  const drivers = namedDrivers(forecast.drivers);
  return (
    <View style={styles.forecast}>
      <View style={styles.head}>
        <View style={styles.title}>
          <ThemedText type="strong">{outcomeName(forecast.outcome)}</ThemedText>
          <ThemedText type="caption" themeColor="textSecondary">
            {momentName(forecast.moment)}, {formatMoment(forecast.made_at)}
          </ThemedText>
        </View>
        <View style={styles.expected}>
          <ThemedText type="value">{formatReturn(forecast.expected)}</ThemedText>
          <ThemedText type="caption" themeColor="textSecondary">
            expected
          </ThemedText>
        </View>
      </View>
      <RangeBar
        ranges={[inner, forecastRange(forecast, 0.95)]}
        horizon={inner.horizon_days}
        extent={extent}
        height={12}
        realized={forecast.realized}
      />
      <ThemedText type="small">{resultSentence(forecast)}</ThemedText>
      {forecast.group_coverage !== null ? (
        <ThemedText type="caption" themeColor="textSecondary">
          Ranges like this one held {formatWeight(forecast.group_coverage)} of the time over the
          past year ({formatCount(forecast.group_forecasts)} ended).
        </ThemedText>
      ) : null}
      {drivers.length ? (
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ expanded: open }}
          hitSlop={10}
          onPress={() => setOpen(!open)}>
          <ThemedText type="smallStrong" themeColor="accent">
            {open ? 'Hide what moves it' : 'What moves it'}
          </ThemedText>
        </Pressable>
      ) : null}
      {open ? <Drivers drivers={drivers} /> : null}
    </View>
  );
}

function resultSentence(forecast: Forecast): string {
  const range = formatRange(forecastRange(forecast));
  const held = forecastHeld(forecast);
  if (held === null) return `Four times in five, ${range} against the market.`;
  const came = formatReturn(forecast.realized!);
  return `It came to ${came}, ${held ? 'inside' : 'outside'} the 80% range of ${range}.`;
}

/** What pushed the expected impact down or up, the strongest first. */
function Drivers({ drivers }: { drivers: { name: string; impact: number }[] }) {
  const most = Math.max(...drivers.map((driver) => Math.abs(driver.impact)));
  const points = (value: number) => formatReturn(value).replace('%', ' pts');
  return (
    <View style={styles.drivers}>
      {drivers.map(({ name, impact }) => (
        <BalanceRow
          key={name}
          label={name}
          negative={Math.max(0, -impact)}
          positive={Math.max(0, impact)}
          most={most}
          format={points}
        />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  forecast: { padding: Spacing.three, gap: Spacing.two + Spacing.half },
  head: { flexDirection: 'row', gap: Spacing.three },
  title: { flex: 1 },
  expected: { alignItems: 'flex-end' },
  drivers: { gap: Spacing.three, paddingTop: Spacing.one },
});
