import { PersistQueryClientProvider } from '@tanstack/react-query-persist-client';
import { DarkTheme, DefaultTheme, Stack, ThemeProvider } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useColorScheme } from 'react-native';

import { persistOptions, queryClient } from '@/api/query-client';
import { SettingsProvider } from '@/settings/settings';
import { useUpdates } from '@/updates/use-updates';

export default function RootLayout() {
  return (
    <SettingsProvider>
      <PersistQueryClientProvider client={queryClient} persistOptions={persistOptions}>
        <Navigation />
      </PersistQueryClientProvider>
    </SettingsProvider>
  );
}

function Navigation() {
  const scheme = useColorScheme();
  useUpdates();
  return (
    <ThemeProvider value={scheme === 'dark' ? DarkTheme : DefaultTheme}>
      <StatusBar style="auto" />
      <Stack screenOptions={{ headerBackButtonDisplayMode: 'minimal' }}>
        <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        <Stack.Screen name="company/[cik]" options={{ title: '' }} />
        <Stack.Screen name="event/[id]" options={{ title: 'Event' }} />
        <Stack.Screen name="holdings" options={{ title: 'Holdings', presentation: 'modal' }} />
        <Stack.Screen name="connect" options={{ title: 'Connect', presentation: 'modal' }} />
        <Stack.Screen name="updates" options={{ title: 'Updates' }} />
      </Stack>
    </ThemeProvider>
  );
}
