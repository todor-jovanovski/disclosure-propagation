import { Stack, router } from 'expo-router';
import { SymbolView } from 'expo-symbols';
import { Pressable, StyleSheet, View } from 'react-native';

import { waiting } from '@/ambient/inbox';
import { useInbox } from '@/ambient/use-inbox';
import { ThemedText } from '@/components/themed-text';
import { Spacing, TOUCH } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** A tab's own stack: its large title, with the updates waiting and Settings beside it, which are
 * in the same place on every tab. */
export function TabStack({ title }: { title: string }) {
  const theme = useTheme();
  return (
    <Stack
      screenOptions={{
        title,
        headerLargeTitle: true,
        headerShadowVisible: false,
        headerLargeTitleShadowVisible: false,
        headerLargeTitleStyle: { color: theme.text },
        headerRight: () => <HeaderActions />,
      }}
    />
  );
}

function HeaderActions() {
  const theme = useTheme();
  const { items } = useInbox();
  const count = waiting(items).length;
  return (
    <View style={styles.actions}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={count ? `Updates, ${count} waiting` : 'Updates'}
        onPress={() => router.push('/updates')}
        style={styles.action}>
        <SymbolView
          name={{ ios: 'bell', android: 'notifications' }}
          size={22}
          tintColor={theme.accent}
        />
        {count ? (
          <View style={[styles.badge, { backgroundColor: theme.accent }]}>
            <ThemedText type="caption" themeColor="onAccent" style={styles.count} numeric>
              {count > 9 ? '9+' : count}
            </ThemedText>
          </View>
        ) : null}
      </Pressable>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Settings"
        onPress={() => router.push('/settings')}
        style={styles.action}>
        <SymbolView
          name={{ ios: 'gearshape', android: 'settings' }}
          size={22}
          tintColor={theme.accent}
        />
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  actions: { flexDirection: 'row', paddingHorizontal: Spacing.half },
  action: { width: TOUCH, height: 40, alignItems: 'center', justifyContent: 'center' },
  badge: {
    position: 'absolute',
    top: 1,
    right: 3,
    minWidth: 17,
    height: 17,
    borderRadius: 9,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: 3,
  },
  count: { fontSize: 11, lineHeight: 14, fontWeight: 700 },
});
