import { Children, type ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A titled group of rows on a card, with a line saying what it shows, an action beside its title
 * and a note under it, each when given. */
export function Section({
  title,
  lead,
  action,
  note,
  children,
}: {
  title?: string;
  lead?: string | null;
  action?: { title: string; onPress: () => void };
  note?: string | null;
  children?: ReactNode;
}) {
  const theme = useTheme();
  const rows = Children.toArray(children);
  return (
    <View style={styles.section}>
      {title ? (
        <View style={styles.head}>
          <View style={styles.title}>
            <ThemedText type="heading" accessibilityRole="header">
              {title}
            </ThemedText>
            {action ? (
              <Pressable accessibilityRole="button" hitSlop={12} onPress={action.onPress}>
                <ThemedText type="smallStrong" themeColor="accent">
                  {action.title}
                </ThemedText>
              </Pressable>
            ) : null}
          </View>
          {lead ? (
            <ThemedText type="small" themeColor="textSecondary">
              {lead}
            </ThemedText>
          ) : null}
        </View>
      ) : null}
      {rows.length ? (
        <View style={[styles.card, { backgroundColor: theme.backgroundElement }]}>
          {rows.map((row, index) => (
            <View key={index}>
              {index > 0 ? (
                <View style={[styles.rule, { backgroundColor: theme.separator }]} />
              ) : null}
              {row}
            </View>
          ))}
        </View>
      ) : null}
      {note ? (
        <ThemedText type="caption" themeColor="textSecondary" style={styles.note}>
          {note}
        </ThemedText>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  section: { gap: Spacing.two + Spacing.half },
  head: { paddingHorizontal: Spacing.one, gap: Spacing.half },
  title: { flexDirection: 'row', justifyContent: 'space-between', alignItems: 'baseline' },
  note: { paddingHorizontal: Spacing.one },
  card: { borderRadius: Radius.card, borderCurve: 'continuous', overflow: 'hidden' },
  rule: { height: StyleSheet.hairlineWidth, marginLeft: Spacing.three },
});
