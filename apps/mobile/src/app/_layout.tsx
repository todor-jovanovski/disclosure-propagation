import { PersistQueryClientProvider } from '@tanstack/react-query-persist-client';
import { DarkTheme, DefaultTheme, Stack, ThemeProvider } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useColorScheme } from 'react-native';

import { persistOptions, queryClient } from '@/api/query-client';
import { useTheme } from '@/hooks/use-theme';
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
  const theme = useTheme();
  useUpdates();
  const base = scheme === 'dark' ? DarkTheme : DefaultTheme;
  const colors = {
    ...base.colors,
    primary: theme.accent,
    background: theme.background,
    card: theme.background,
    text: theme.text,
    border: theme.separator,
  };
  return (
    <ThemeProvider value={{ ...base, colors }}>
      <StatusBar style="auto" />
      <Stack screenOptions={{ headerBackButtonDisplayMode: 'minimal', headerShadowVisible: false }}>
        <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
        <Stack.Screen name="company/[cik]" options={{ title: '' }} />
        <Stack.Screen name="event/[id]" options={{ title: '' }} />
        <Stack.Screen name="holdings" options={{ title: 'Holdings', presentation: 'modal' }} />
        <Stack.Screen name="connect" options={{ title: 'Connect', presentation: 'modal' }} />
        <Stack.Screen name="updates" options={{ title: 'Updates' }} />
        <Stack.Screen name="settings/index" options={{ title: 'Settings' }} />
        <Stack.Screen name="settings/connection" options={{ title: 'Connection' }} />
        <Stack.Screen name="settings/replay" options={{ title: 'Replay' }} />
        <Stack.Screen name="settings/delivery" options={{ title: 'Delivery' }} />
        <Stack.Screen name="settings/data" options={{ title: 'Data and models' }} />
      </Stack>
    </ThemeProvider>
  );
}
