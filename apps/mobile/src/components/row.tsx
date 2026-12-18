import type { ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A row with an optional mark before it, a label with a detail and chips under it, and a value on
 * the right; pressable when `onPress` is given. The detail shows two lines unless `fullDetail`. */
export function Row({
  leading,
  label,
  detail,
  fullDetail = false,
  accessory,
  value,
  valueDetail,
  onPress,
  accessibilityLabel,
}: {
  leading?: ReactNode;
  label: ReactNode;
  detail?: ReactNode;
  fullDetail?: boolean;
  accessory?: ReactNode;
  value?: ReactNode;
  valueDetail?: ReactNode;
  onPress?: () => void;
  accessibilityLabel?: string;
}) {
  const theme = useTheme();
  const content = (
    <View style={styles.row}>
      {leading}
      <View style={styles.left}>
        <ThemedText type="strong">{label}</ThemedText>
        {detail ? (
          <ThemedText
            type="small"
            themeColor="textSecondary"
            numberOfLines={fullDetail ? undefined : 2}>
            {detail}
          </ThemedText>
        ) : null}
        {accessory}
      </View>
      {value !== undefined ? (
        <View style={styles.right}>
          {typeof value === 'string' ? <ThemedText type="value">{value}</ThemedText> : value}
          {valueDetail ? (
            <ThemedText type="caption" themeColor="textSecondary" numeric>
              {valueDetail}
            </ThemedText>
          ) : null}
        </View>
      ) : null}
      {onPress ? (
        <ThemedText type="heading" themeColor="textTertiary">
          ›
        </ThemedText>
      ) : null}
    </View>
  );
  if (!onPress) return content;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={accessibilityLabel}
      onPress={onPress}
      style={({ pressed }) => pressed && { backgroundColor: theme.backgroundSelected }}>
      {content}
    </Pressable>
  );
}

/** A paragraph row for a Section. */
export function TextRow({ children }: { children: ReactNode }) {
  return (
    <View style={styles.text}>
      <ThemedText type="small" themeColor="textSecondary">
        {children}
      </ThemedText>
    </View>
  );
}

const styles = StyleSheet.create({
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.three - Spacing.one,
    paddingHorizontal: Spacing.three,
    paddingVertical: Spacing.two + Spacing.one,
    minHeight: 52,
  },
  left: { flex: 1, gap: Spacing.half + 1 },
  right: { alignItems: 'flex-end', gap: Spacing.one },
  text: { paddingHorizontal: Spacing.three, paddingVertical: Spacing.two + Spacing.one },
});
