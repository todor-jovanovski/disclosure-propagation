import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** One thing with what weighs against and for, as bars to either side of an axis; `most` is the
 * scale the rows share. */
export function BalanceRow({
  label,
  negative,
  positive,
  most,
  format,
}: {
  label: string;
  negative: number;
  positive: number;
  most: number;
  format: (value: number) => string;
}) {
  const theme = useTheme();
  const width = (value: number) => `${most ? (value / most) * 100 : 0}%` as const;
  return (
    <View
      accessible
      accessibilityLabel={`${label}: ${format(-negative)} against, ${format(positive)} for`}
      style={styles.row}>
      <View style={styles.head}>
        <ThemedText type="small">{label}</ThemedText>
        <ThemedText type="caption" themeColor="textSecondary" numeric>
          {[negative ? format(-negative) : null, positive ? format(positive) : null]
            .filter(Boolean)
            .join('  ')}
        </ThemedText>
      </View>
      <View style={styles.bars}>
        <View style={[styles.half, styles.left]}>
          <View style={[styles.bar, { width: width(negative), backgroundColor: theme.downside }]} />
        </View>
        <View style={[styles.axis, { backgroundColor: theme.textTertiary }]} />
        <View style={styles.half}>
          <View style={[styles.bar, { width: width(positive), backgroundColor: theme.upside }]} />
        </View>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  row: { gap: Spacing.one },
  head: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline' },
  bars: { flexDirection: 'row', alignItems: 'center' },
  half: { flex: 1, height: 10 },
  left: { alignItems: 'flex-end' },
  bar: { height: '100%', borderRadius: 3 },
  axis: { width: 1.5, height: 16 },
});
