import { formatShortDate } from '@disprop/shared';
import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Radius, type ThemeColor } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A calendar date as a tile: its month in the tone's color over its day. */
export function DateTile({ date, tone = 'accent' }: { date: string; tone?: ThemeColor }) {
  const theme = useTheme();
  return (
    <View
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      style={[
        styles.tile,
        { backgroundColor: `${theme[tone]}1A`, borderColor: `${theme[tone]}33` },
      ]}>
      <ThemedText type="caption" style={[styles.month, { color: theme[tone] }]}>
        {formatShortDate(date).split(' ')[0].toUpperCase()}
      </ThemedText>
      <ThemedText type="value" style={styles.day}>
        {Number(date.slice(8))}
      </ThemedText>
    </View>
  );
}

const styles = StyleSheet.create({
  tile: {
    width: 40,
    height: 42,
    borderRadius: Radius.medium,
    borderWidth: StyleSheet.hairlineWidth,
    alignItems: 'center',
    justifyContent: 'center',
  },
  month: { fontSize: 10, lineHeight: 12, fontWeight: 700, letterSpacing: 0.4 },
  day: { lineHeight: 20 },
});
