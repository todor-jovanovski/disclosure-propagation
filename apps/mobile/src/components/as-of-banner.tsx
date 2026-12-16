import { formatMoment } from '@disprop/shared';
import { router } from 'expo-router';
import { Pressable, StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';
import { useSettings } from '@/settings/settings';

/** Says that the app replays a past moment, whenever it does; tapping it opens Settings, where
 * the moment is set. */
export function AsOfBanner() {
  const { asOf, replay } = useSettings();
  const theme = useTheme();
  if (asOf === null) return null;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityHint="Opens Settings, where the replayed moment is set"
      onPress={() => router.navigate('/settings')}
      style={({ pressed }) => [
        styles.banner,
        { backgroundColor: theme.noticeBackground, opacity: pressed ? 0.7 : 1 },
      ]}>
      <View style={[styles.dot, { backgroundColor: theme.notice }]} />
      <View style={styles.text}>
        <ThemedText type="smallStrong" themeColor="notice">
          Replaying {formatMoment(asOf)}
        </ThemedText>
        <ThemedText type="caption" themeColor="notice">
          {replay?.runningSince
            ? 'The clock runs from there; everything shown was known at each moment.'
            : 'Everything shown was known then.'}
        </ThemedText>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  banner: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.two + Spacing.one,
    borderRadius: Radius.card,
    paddingHorizontal: Spacing.three,
    paddingVertical: Spacing.two + Spacing.one,
  },
  dot: { width: 8, height: 8, borderRadius: 4 },
  text: { flex: 1, gap: Spacing.half },
});
