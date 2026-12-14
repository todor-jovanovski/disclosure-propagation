// https://docs.expo.dev/guides/using-eslint/
import { defineConfig } from 'eslint/config';
import expoConfig from 'eslint-config-expo/flat.js';

export default defineConfig([
  expoConfig,
  // The package has no React; the setting only stops the React rules from looking for it.
  { settings: { react: { version: '19.3' } } },
  { ignores: ['src/schema.ts'] },
]);
