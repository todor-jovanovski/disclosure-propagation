import { formatWeekday } from '@disprop/shared';
import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

const BAR = 56;

/** The coming sessions as columns, each as tall as the number of releases expected on it, those of
 * the user's own companies at the foot in the accent. */
export function WeekDays({
  sessions,
  counts,
}: {
  sessions: string[];
  counts: Map<string, { own: number; all: number }>;
}) {
  const theme = useTheme();
  const most = Math.max(1, ...[...counts.values()].map((count) => count.all));
  return (
    <View style={styles.days}>
      {sessions.map((session) => {
        const { own, all } = counts.get(session) ?? { own: 0, all: 0 };
        const weekday = formatWeekday(session);
        return (
          <View
            key={session}
            accessible
            accessibilityLabel={`${weekday} ${Number(session.slice(8))}: ${all} expected, ${own} at your companies`}
            style={styles.day}>
            <ThemedText type="caption" themeColor="textSecondary" numeric>
              {all || ' '}
            </ThemedText>
            <View style={[styles.track, { backgroundColor: theme.track }]}>
              <View
                style={{ height: ((all - own) / most) * BAR, backgroundColor: theme.range95 }}
              />
              <View style={{ height: (own / most) * BAR, backgroundColor: theme.range80 }} />
            </View>
            <ThemedText type="caption" themeColor="textSecondary">
              {weekday}
            </ThemedText>
            <ThemedText type="value">{Number(session.slice(8))}</ThemedText>
          </View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  days: { flexDirection: 'row', gap: Spacing.two, padding: Spacing.three },
  day: { flex: 1, alignItems: 'center' },
  track: {
    width: '100%',
    height: BAR,
    borderRadius: 8,
    overflow: 'hidden',
    justifyContent: 'flex-end',
    marginBottom: Spacing.two,
    marginTop: Spacing.half,
  },
});
