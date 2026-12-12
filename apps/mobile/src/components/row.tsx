import type { ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A row with a label, an optional detail under it and a value on the right; pressable when
 * `onPress` is given. */
export function Row({
  label,
  detail,
  value,
  valueDetail,
  onPress,
}: {
  label: ReactNode;
  detail?: ReactNode;
  value?: ReactNode;
  valueDetail?: ReactNode;
  onPress?: () => void;
}) {
  const theme = useTheme();
  const content = (
    <View style={styles.row}>
      <View style={styles.left}>
        <ThemedText type="strong">{label}</ThemedText>
        {detail ? (
          <ThemedText type="small" themeColor="textSecondary">
            {detail}
          </ThemedText>
        ) : null}
      </View>
      {value !== undefined ? (
        <View style={styles.right}>
          <ThemedText>{value}</ThemedText>
          {valueDetail ? (
            <ThemedText type="small" themeColor="textSecondary">
              {valueDetail}
            </ThemedText>
          ) : null}
        </View>
      ) : null}
      {onPress ? (
        <ThemedText type="heading" themeColor="textSecondary">
          ›
        </ThemedText>
      ) : null}
    </View>
  );
  if (!onPress) return content;
  return (
    <Pressable
      accessibilityRole="button"
      onPress={onPress}
      style={({ pressed }) => pressed && { backgroundColor: theme.backgroundSelected }}>
      {content}
    </Pressable>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.three,
    paddingHorizontal: Spacing.three,
    paddingVertical: Spacing.two + Spacing.one,
    minHeight: 48,
  },
  left: { flex: 1, gap: Spacing.half },
  right: { alignItems: 'flex-end', gap: Spacing.half },
  text: { paddingHorizontal: Spacing.three, paddingVertical: Spacing.two + Spacing.one },
});

/** A paragraph row for a Section. */
export function TextRow({ children }: { children: ReactNode }) {
  return (
    <View style={styles.text}>
      <ThemedText type="small">{children}</ThemedText>
    </View>
  );
}
