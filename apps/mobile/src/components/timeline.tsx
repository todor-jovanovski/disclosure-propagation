import { Pressable, StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing, type ThemeColor } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

export type Step = {
  key: string;
  when: string;
  label: string;
  detail?: string;
  tone?: ThemeColor;
  onPress?: () => void;
};

const DOT = 12;

/** Steps in time order on a line, each a dot in its tone; a step with `onPress` opens something. */
export function Timeline({ steps }: { steps: Step[] }) {
  const theme = useTheme();
  return (
    <View style={styles.timeline}>
      {steps.map((step, index) => {
        const last = index === steps.length - 1;
        const content = (
          <View style={styles.step}>
            <View style={styles.rail}>
              <View
                style={[
                  styles.dot,
                  {
                    borderColor: theme[step.tone ?? 'accent'],
                    backgroundColor: theme.backgroundElement,
                  },
                ]}
              />
              {last ? null : <View style={[styles.line, { backgroundColor: theme.separator }]} />}
            </View>
            <View style={[styles.body, !last && styles.spaced]}>
              <ThemedText type="caption" themeColor="textSecondary" numeric>
                {step.when}
              </ThemedText>
              <ThemedText type="strong">{step.label}</ThemedText>
              {step.detail ? (
                <ThemedText type="small" themeColor="textSecondary">
                  {step.detail}
                </ThemedText>
              ) : null}
            </View>
            {step.onPress ? (
              <ThemedText type="heading" themeColor="textTertiary" style={styles.chevron}>
                ›
              </ThemedText>
            ) : null}
          </View>
        );
        return step.onPress ? (
          <Pressable
            key={step.key}
            accessibilityRole="button"
            onPress={step.onPress}
            style={({ pressed }) => pressed && { backgroundColor: theme.backgroundSelected }}>
            {content}
          </Pressable>
        ) : (
          <View key={step.key}>{content}</View>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
  timeline: { paddingVertical: Spacing.three },
  step: { flexDirection: 'row', gap: Spacing.three, paddingHorizontal: Spacing.three },
  rail: { width: DOT, alignItems: 'center' },
  dot: { width: DOT, height: DOT, borderRadius: DOT / 2, borderWidth: 3, marginTop: 3 },
  line: { width: 2, flex: 1, marginTop: Spacing.one },
  body: { flex: 1, gap: Spacing.half },
  spaced: { paddingBottom: Spacing.three },
  chevron: { alignSelf: 'center' },
});
