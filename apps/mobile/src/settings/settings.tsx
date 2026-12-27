import Storage from 'expo-sqlite/kv-store';
import * as SecureStore from 'expo-secure-store';
import { createContext, use, useEffect, useState, type ReactNode } from 'react';
import { AppState } from 'react-native';

import { queryClient } from '@/api/query-client';
import { replayMoment } from '@/settings/moment';

const BASE_URL_KEY = 'api.baseUrl';
const TOKEN_KEY = 'api.token';
const AS_OF_KEY = 'asOf';
const RUNNING_KEY = 'asOf.runningSince';
// A running replay's moment moves by the minute.
const TICK_MS = 60_000;

export type Connection = {
  /** The API's origin, such as `http://192.168.1.20:8000`. */
  baseUrl: string;
  /** The device token (ADR-0021), kept in the platform's secure store. */
  token: string;
};

/** A replay of a past moment, standing still or with its clock running from when it started. */
export type Replay = { moment: string; runningSince: string | null };

type Settings = {
  connection: Connection | null;
  replay: Replay | null;
  /** The moment the app answers as of now, as an ISO 8601 string, or null to follow the present. */
  asOf: string | null;
  setConnection: (connection: Connection) => void;
  /** Replays a moment, with its clock running or not, or follows the present with null. */
  setReplay: (moment: string | null, running?: boolean) => void;
};

const SettingsContext = createContext<Settings | null>(null);

/** The saved connection, read synchronously so that background tasks can use it too. */
export function readConnection(): Connection | null {
  const baseUrl = Storage.getItemSync(BASE_URL_KEY);
  const token = SecureStore.getItem(TOKEN_KEY);
  return baseUrl && token ? { baseUrl, token } : null;
}

export function readReplay(): Replay | null {
  const moment = Storage.getItemSync(AS_OF_KEY);
  return moment ? { moment, runningSince: Storage.getItemSync(RUNNING_KEY) || null } : null;
}

/** The moment to answer as of now, or null to follow the present. */
export function readAsOf(now = new Date()): string | null {
  const replay = readReplay();
  return replay ? replayMoment(replay.moment, replay.runningSince, now) : null;
}

export function SettingsProvider({ children }: { children: ReactNode }) {
  const [connection, setConnectionState] = useState(readConnection);
  const [replay, setReplayState] = useState(readReplay);
  // The clock a running replay's moment follows, as state so that every screen moves with it.
  const [now, setNow] = useState(() => Date.now());
  const runningSince = replay?.runningSince ?? null;

  useEffect(() => {
    if (runningSince === null) return;
    const tick = () => setNow(Date.now());
    const timer = setInterval(tick, TICK_MS);
    const subscription = AppState.addEventListener('change', (state) => {
      if (state === 'active') tick();
    });
    return () => {
      clearInterval(timer);
      subscription.remove();
    };
  }, [runningSince]);

  const settings: Settings = {
    connection,
    replay,
    asOf: replay ? replayMoment(replay.moment, replay.runningSince, new Date(now)) : null,
    setConnection(next) {
      const baseUrl = next.baseUrl.trim().replace(/\/+$/, '');
      // What another server answered is not what this one would.
      if (baseUrl !== connection?.baseUrl) queryClient.clear();
      Storage.setItemSync(BASE_URL_KEY, baseUrl);
      SecureStore.setItem(TOKEN_KEY, next.token.trim());
      setConnectionState({ baseUrl, token: next.token.trim() });
    },
    setReplay(moment, running = false) {
      if (moment === null) {
        Storage.removeItemSync(AS_OF_KEY);
        Storage.removeItemSync(RUNNING_KEY);
        setReplayState(null);
        return;
      }
      const started = Date.now();
      const runningSince = running ? new Date(started).toISOString() : null;
      Storage.setItemSync(AS_OF_KEY, moment);
      if (runningSince) Storage.setItemSync(RUNNING_KEY, runningSince);
      else Storage.removeItemSync(RUNNING_KEY);
      setReplayState({ moment, runningSince });
      setNow(started);
    },
  };
  return <SettingsContext value={settings}>{children}</SettingsContext>;
}

export function useSettings(): Settings {
  const settings = use(SettingsContext);
  if (settings === null) throw new Error('useSettings needs a SettingsProvider');
  return settings;
}
