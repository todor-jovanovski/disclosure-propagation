import { formatMoment } from '@disprop/shared';
import { router } from 'expo-router';
import { Pressable, StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Radius, Spacing, TOUCH } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';
import { useSettings } from '@/settings/settings';

/** Says that the app replays a past moment, whenever it does; tapping it opens the page where the
 * moment is set. */
export function AsOfBanner() {
  const { asOf, replay } = useSettings();
  const theme = useTheme();
  if (asOf === null) return null;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityHint="Opens the page where the replayed moment is set"
      onPress={() => router.push('/settings/replay')}
      style={({ pressed }) => [
        styles.banner,
        { backgroundColor: theme.noticeBackground, opacity: pressed ? 0.7 : 1 },
      ]}>
      <View style={styles.text}>
        <ThemedText type="smallStrong" themeColor="notice">
          Replaying {formatMoment(asOf)}
        </ThemedText>
        <ThemedText type="caption" themeColor="notice">
          {replay?.runningSince
            ? 'The clock is running. You see only what was known then.'
            : 'You see only what was known then.'}
        </ThemedText>
      </View>
      <ThemedText type="smallStrong" themeColor="notice">
        Change
      </ThemedText>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  banner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.three,
    minHeight: TOUCH,
    borderRadius: Radius.card,
    borderCurve: 'continuous',
    paddingHorizontal: Spacing.three,
    paddingVertical: Spacing.two + Spacing.one,
  },
  text: { flex: 1 },
});
