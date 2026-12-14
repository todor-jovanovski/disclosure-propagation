import { Linking, Pressable, StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing, type ThemeColor } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A Verified quote set off by a bar in its color, with where it was filed under it; the source
 * opens the filing on EDGAR when it has an address. */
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
    <View style={[styles.quote, { borderLeftColor: theme[color] }]}>
      <ThemedText type="small" style={styles.text}>
        “{text}”
      </ThemedText>
      {source ? (
        url ? (
          <Pressable
            accessibilityRole="link"
            accessibilityHint="Opens the filing on EDGAR"
            hitSlop={6}
            onPress={() => void Linking.openURL(url)}>
            <ThemedText type="caption" themeColor="accent">
              {source} ›
            </ThemedText>
          </Pressable>
        ) : (
          <ThemedText type="caption" themeColor="textSecondary">
            {source}
          </ThemedText>
        )
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  quote: { borderLeftWidth: 3, paddingLeft: Spacing.two + Spacing.one, gap: Spacing.one },
  text: { fontStyle: 'italic' },
});
