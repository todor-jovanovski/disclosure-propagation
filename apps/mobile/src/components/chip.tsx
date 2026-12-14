import type { ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Radius, Spacing, type ThemeColor } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A short label on a tint of its color; outlined, it marks something uncertain, such as an
 * estimated date. */
export function Chip({
  label,
  color = 'textSecondary',
  outlined = false,
}: {
  label: string;
  color?: ThemeColor;
  outlined?: boolean;
}) {
  const theme = useTheme();
  const tint = theme[color];
  return (
    <View
      style={[
        styles.chip,
        outlined
          ? { borderColor: tint, borderWidth: StyleSheet.hairlineWidth * 2, borderStyle: 'dashed' }
          : { backgroundColor: `${tint}1F` },
      ]}>
      <ThemedText type="caption" style={[styles.label, { color: tint }]} numberOfLines={1}>
        {label}
      </ThemedText>
    </View>
  );
}

/** Chips in a row that wraps. */
export function Chips({ children }: { children: ReactNode }) {
  return <View style={styles.row}>{children}</View>;
}

const styles = StyleSheet.create({
  chip: {
    alignSelf: 'flex-start',
    borderRadius: Radius.pill,
    paddingHorizontal: Spacing.two,
    paddingVertical: Spacing.half,
  },
  label: { fontWeight: 600 },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: Spacing.one + Spacing.half },
});
