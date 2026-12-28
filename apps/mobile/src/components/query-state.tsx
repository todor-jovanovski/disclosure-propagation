import type { UseQueryResult } from '@tanstack/react-query';
import { router } from 'expo-router';
import type { ReactNode } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { Answer } from '@/components/answer';
import { ActionButton } from '@/components/form';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';
import { useSettings } from '@/settings/settings';

/** Renders a query's data, or why there is none and what to do about it: no connection yet,
 * loading, or an error. A failed refresh keeps showing the cached data with a note. */
export function QueryState<T>({
  query,
  children,
}: {
  query: UseQueryResult<T>;
  children: (data: T) => ReactNode;
}) {
  const theme = useTheme();
  const { connection } = useSettings();
  if (connection === null) {
    return (
      <>
        <Answer detail="Disprop reads its ranges, links and filings from a server you run yourself, over your private network.">
          Connect the app to your server.
        </Answer>
        <Section>
          <ActionButton
            primary
            title="Connect"
            onPress={() => router.push('/settings/connection')}
          />
        </Section>
      </>
    );
  }
  if (query.data !== undefined) {
    return (
      <>
        {query.isError ? (
          <ThemedText type="caption" themeColor="notice" style={styles.note}>
            Your server cannot be reached. This is what was loaded{' '}
            {new Date(query.dataUpdatedAt).toLocaleString()}.
          </ThemedText>
        ) : null}
        {children(query.data)}
      </>
    );
  }
  if (query.isError) {
    return (
      <>
        <Answer detail={query.error.message}>This could not be loaded.</Answer>
        <Section>
          <ActionButton title="Try again" onPress={() => void query.refetch()} />
          <ActionButton
            title="Check the connection"
            onPress={() => router.push('/settings/connection')}
          />
        </Section>
      </>
    );
  }
  return (
    <View style={styles.loading}>
      <ActivityIndicator color={theme.accent} accessibilityLabel="Loading" />
    </View>
  );
}

const styles = StyleSheet.create({
  loading: { alignItems: 'center', paddingVertical: Spacing.six },
  note: { paddingHorizontal: Spacing.one },
});
