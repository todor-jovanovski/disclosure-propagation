import type { ReactNode } from 'react';
import { StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';

/** What a screen has to say, first and in one sentence, with what qualifies it under it. */
export function Answer({ children, detail }: { children: ReactNode; detail?: ReactNode }) {
  return (
    <View style={styles.answer}>
      <ThemedText type="answer" accessibilityRole="header">
        {children}
      </ThemedText>
      {detail ? (
        <ThemedText type="small" themeColor="textSecondary">
          {detail}
        </ThemedText>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  answer: { gap: Spacing.two, paddingHorizontal: Spacing.one },
});
