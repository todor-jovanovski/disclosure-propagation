import type { ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing, type ThemeColor } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A short label led by a dot of the color that means it; the dot is hollow for something
 * uncertain, such as an estimated date. */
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
    <View style={styles.chip}>
      <View
        style={[
          styles.dot,
          outlined ? { borderColor: tint, borderWidth: 1.5 } : { backgroundColor: tint },
        ]}
      />
      <ThemedText type="caption" themeColor="textSecondary" numberOfLines={1}>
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
  chip: { flexDirection: 'row', alignItems: 'center', gap: Spacing.one + Spacing.half },
  dot: { width: 8, height: 8, borderRadius: 4 },
  row: { flexDirection: 'row', flexWrap: 'wrap', columnGap: Spacing.three, rowGap: Spacing.half },
});
