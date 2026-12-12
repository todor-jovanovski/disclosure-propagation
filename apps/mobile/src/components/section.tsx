import { Children, type ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { ThemedView } from '@/components/themed-view';
import { Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A titled group of rows on a card, with a note under it when given. */
export function Section({
  title,
  note,
  children,
}: {
  title?: string;
  note?: string | null;
  children?: ReactNode;
}) {
  const theme = useTheme();
  const rows = Children.toArray(children);
  return (
    <View style={styles.section}>
      {title ? (
        <ThemedText type="caption" themeColor="textSecondary" style={styles.title}>
          {title.toUpperCase()}
        </ThemedText>
      ) : null}
      {rows.length ? (
        <ThemedView type="backgroundElement" style={styles.card}>
          {rows.map((row, index) => (
            <View
              key={index}
              style={
                index > 0 && {
                  borderTopColor: theme.separator,
                  borderTopWidth: StyleSheet.hairlineWidth,
                }
              }>
              {row}
            </View>
          ))}
        </ThemedView>
      ) : null}
      {note ? (
        <ThemedText type="caption" themeColor="textSecondary" style={styles.title}>
          {note}
        </ThemedText>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  section: { gap: Spacing.two },
  title: { paddingHorizontal: Spacing.three },
  card: { borderRadius: Radius.card, overflow: 'hidden' },
});
