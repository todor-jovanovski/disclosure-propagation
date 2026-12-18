import type { ConfigContext, ExpoConfig } from 'expo/config';
import { type ConfigPlugin, withInfoPlist } from 'expo/config-plugins';

const TIME_SENSITIVE = 'com.apple.developer.usernotifications.time-sensitive';

/**
 * The app's config is app.json's. `DISPROP_IOS_FREE_TEAM=<team ID>` makes it a development build
 * for an iPhone signed by a free Apple team (a Personal Team), which can hold neither the push nor
 * the Time Sensitive entitlement, nor register the identifiers of the paid team's build. Its bundle
 * identifier, and so its App Group, ends in the team ID instead.
 */
export default ({ config }: ConfigContext): ExpoConfig => {
  const team = process.env.DISPROP_IOS_FREE_TEAM;
  return team ? forFreeTeam(config as ExpoConfig, team) : (config as ExpoConfig);
};

function forFreeTeam(config: ExpoConfig, team: string): ExpoConfig {
  if (!/^[A-Z0-9]{10}$/.test(team)) {
    throw new Error(
      `DISPROP_IOS_FREE_TEAM must be a team ID of ten letters and digits, not "${team}"`
    );
  }
  const entitlements = Object.fromEntries(
    Object.entries(config.ios?.entitlements ?? {}).filter(([key]) => key !== TIME_SENSITIVE)
  );
  const withoutPushes: [string, unknown] = [
    'expo-notifications',
    { enableRemoteNotifications: false },
  ];
  const plugins = (config.plugins ?? []).map((plugin) =>
    (Array.isArray(plugin) ? plugin[0] : plugin) === 'expo-notifications' ? withoutPushes : plugin
  );
  return withPushBackgroundMode({
    ...config,
    ios: {
      ...config.ios,
      appleTeamId: team,
      bundleIdentifier: `${config.ios?.bundleIdentifier}.${team.toLowerCase()}`,
      entitlements,
    },
    plugins,
  });
}

/** Keeps the background mode for pushes without the push entitlement, so the app registers its push
 * task as the paid team's build does, though no push can reach it. */
const withPushBackgroundMode: ConfigPlugin = (config) =>
  withInfoPlist(config, (plistConfig) => {
    const modes: string[] = plistConfig.modResults.UIBackgroundModes ?? [];
    if (!modes.includes('remote-notification')) {
      plistConfig.modResults.UIBackgroundModes = [...modes, 'remote-notification'];
    }
    return plistConfig;
  });
