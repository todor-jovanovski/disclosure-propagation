import type { UseQueryResult } from '@tanstack/react-query';
import { Link } from 'expo-router';
import type { ReactNode } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { useSettings } from '@/settings/settings';

/** Renders a query's data, or why there is none: no connection yet, loading, or an error. A
 * failed refresh keeps showing the cached data with a note. */
export function QueryState<T>({
  query,
  children,
}: {
  query: UseQueryResult<T>;
  children: (data: T) => ReactNode;
}) {
  const { connection } = useSettings();
  if (connection === null) {
    return (
      <View style={styles.state}>
        <ThemedText>The app needs its API.</ThemedText>
        <Link href="/settings" style={styles.link}>
          <ThemedText type="link">Connect in Settings</ThemedText>
        </Link>
      </View>
    );
  }
  if (query.data !== undefined) {
    return (
      <>
        {query.isError ? (
          <ThemedText type="caption" themeColor="textSecondary">
            Offline: showing what was loaded {new Date(query.dataUpdatedAt).toLocaleString()}.
          </ThemedText>
        ) : null}
        {children(query.data)}
      </>
    );
  }
  if (query.isError) {
    return (
      <View style={styles.state}>
        <ThemedText>{query.error.message}</ThemedText>
      </View>
    );
  }
  return (
    <View style={styles.state}>
      <ActivityIndicator />
    </View>
  );
}

const styles = StyleSheet.create({
  state: { alignItems: 'center', gap: Spacing.two, paddingVertical: Spacing.five },
  link: { paddingVertical: Spacing.two },
});
