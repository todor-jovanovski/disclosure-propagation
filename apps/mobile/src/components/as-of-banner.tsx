import { formatMoment } from '@disprop/shared';
import { StyleSheet } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { ThemedView } from '@/components/themed-view';
import { Spacing } from '@/constants/theme';
import { useSettings } from '@/settings/settings';

/** Says that the app replays a past moment, whenever it does. */
export function AsOfBanner() {
  const { asOf } = useSettings();
  if (asOf === null) return null;
  return (
    <ThemedView type="noticeBackground" style={styles.banner}>
      <ThemedText type="small" themeColor="notice">
        Replaying as of {formatMoment(asOf)}: everything shown was known then.
      </ThemedText>
    </ThemedView>
  );
}

const styles = StyleSheet.create({
  banner: { borderRadius: 12, padding: Spacing.three },
});
