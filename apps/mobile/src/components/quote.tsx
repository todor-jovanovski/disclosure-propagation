import { Linking, Pressable, StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing, type ThemeColor } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A Verified quote in the filing's own voice, marked with the color of what it bears on, with
 * where it was filed under it; the source opens the filing on EDGAR when it has an address. */
export function Quote({
  text,
  source,
  url,
  color = 'accent',
}: {
  text: string;
  source?: string;
  url?: string;
  color?: ThemeColor;
}) {
  const theme = useTheme();
  return (
    <View style={styles.quote}>
      <View style={[styles.mark, { backgroundColor: theme[color] }]} />
      <View style={styles.body}>
        <ThemedText type="quote">“{text}”</ThemedText>
        {source ? (
          url ? (
            <Pressable
              accessibilityRole="link"
              accessibilityHint="Opens the filing on EDGAR"
              hitSlop={10}
              onPress={() => void Linking.openURL(url)}>
              <ThemedText type="caption" themeColor="accent">
                {source}
              </ThemedText>
            </Pressable>
          ) : (
            <ThemedText type="caption" themeColor="textSecondary">
              {source}
            </ThemedText>
          )
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  quote: { flexDirection: 'row', gap: Spacing.two + Spacing.one },
  mark: { width: 3, borderRadius: 1.5 },
  body: { flex: 1, gap: Spacing.one },
});
