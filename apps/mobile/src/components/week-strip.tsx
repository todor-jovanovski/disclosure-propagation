import { formatWeekday, type Relation } from '@disprop/shared';
import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

const DOTS = 4;

/** The coming sessions as columns, each with a dot per expected Earnings Event in the color of its
 * company's relation to the user's (held, watched, linked to one of those, or moving with one), over
 * a legend. */
export function WeekStrip({
  sessions,
  relations,
}: {
  sessions: string[];
  relations: Map<string, Relation[]>;
}) {
  const theme = useTheme();
  const colors: Record<Relation, string> = {
    holding: theme.holding,
    watchlist: theme.watchlist,
    linked: theme.linked,
    moves_with: theme.movesWith,
  };
  return (
    <View>
      <View style={styles.strip}>
        {sessions.map((session) => {
          const day = relations.get(session) ?? [];
          return (
            <View
              key={session}
              style={[styles.day, day.length > 0 && { backgroundColor: theme.accentSoft }]}
              accessibilityLabel={`${formatWeekday(session)} ${Number(session.slice(8))}: ${day.length} expected`}>
              <ThemedText type="caption" themeColor="textSecondary">
                {formatWeekday(session).toUpperCase()}
              </ThemedText>
              <ThemedText type="value">{Number(session.slice(8))}</ThemedText>
              <View style={styles.dots}>
                {day.slice(0, DOTS).map((relation, index) => (
                  <View key={index} style={[styles.dot, { backgroundColor: colors[relation] }]} />
                ))}
                {day.length > DOTS ? (
                  <ThemedText type="caption" themeColor="textSecondary">
                    +{day.length - DOTS}
                  </ThemedText>
                ) : null}
              </View>
            </View>
          );
        })}
      </View>
      <RelationLegend />
    </View>
  );
}

function RelationLegend() {
  const theme = useTheme();
  const items = [
    ['Held', theme.holding],
    ['Watched', theme.watchlist],
    ['Linked', theme.linked],
    ['Moves with', theme.movesWith],
  ] as const;
  return (
    <View style={styles.legend}>
      {items.map(([label, color]) => (
        <View key={label} style={styles.legendItem}>
          <View style={[styles.dot, { backgroundColor: color }]} />
          <ThemedText type="caption" themeColor="textSecondary">
            {label}
          </ThemedText>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  strip: { flexDirection: 'row', gap: Spacing.one, padding: Spacing.two },
  day: {
    flex: 1,
    alignItems: 'center',
    gap: Spacing.one,
    paddingVertical: Spacing.two + Spacing.one,
    borderRadius: Radius.medium,
  },
  dots: { flexDirection: 'row', gap: 3, minHeight: 12, alignItems: 'center' },
  dot: { width: 7, height: 7, borderRadius: 3.5 },
  legend: {
    flexDirection: 'row',
    gap: Spacing.three,
    paddingHorizontal: Spacing.three,
    paddingBottom: Spacing.three,
  },
  legendItem: { flexDirection: 'row', alignItems: 'center', gap: Spacing.one + Spacing.half },
});
