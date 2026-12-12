import Storage from 'expo-sqlite/kv-store';
import * as SecureStore from 'expo-secure-store';
import { createContext, use, useState, type ReactNode } from 'react';

const BASE_URL_KEY = 'api.baseUrl';
const TOKEN_KEY = 'api.token';
const AS_OF_KEY = 'asOf';

export type Connection = {
  /** The API's origin, such as `http://192.168.1.20:8000`. */
  baseUrl: string;
  /** The device token (ADR-0021), kept in the platform's secure store. */
  token: string;
};

type Settings = {
  connection: Connection | null;
  /** The moment the app answers as of, as an ISO 8601 string, or null to follow the present. */
  asOf: string | null;
  setConnection: (connection: Connection) => void;
  setAsOf: (asOf: string | null) => void;
};

const SettingsContext = createContext<Settings | null>(null);

/** The saved connection, read synchronously so that background tasks can use it too. */
export function readConnection(): Connection | null {
  const baseUrl = Storage.getItemSync(BASE_URL_KEY);
  const token = SecureStore.getItem(TOKEN_KEY);
  return baseUrl && token ? { baseUrl, token } : null;
}

/** The saved moment to answer as of, or null to follow the present. */
export function readAsOf(): string | null {
  return Storage.getItemSync(AS_OF_KEY) || null;
}

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [connection, setConnectionState] = useState(readConnection);
  const [asOf, setAsOfState] = useState(readAsOf);

  const settings: Settings = {
    connection,
    asOf,
    setConnection(next) {
      const baseUrl = next.baseUrl.trim().replace(/\/+$/, '');
      Storage.setItemSync(BASE_URL_KEY, baseUrl);
      SecureStore.setItem(TOKEN_KEY, next.token.trim());
      setConnectionState({ baseUrl, token: next.token.trim() });
    },
    setAsOf(next) {
      if (next === null) Storage.removeItemSync(AS_OF_KEY);
      else Storage.setItemSync(AS_OF_KEY, next);
      setAsOfState(next);
    },
  };
  return <SettingsContext value={settings}>{children}</SettingsContext>;
}

export function useSettings(): Settings {
  const settings = use(SettingsContext);
  if (settings === null) throw new Error('useSettings needs a SettingsProvider');
  return settings;
}
