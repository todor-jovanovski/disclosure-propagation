import { openDatabaseSync, type SQLiteDatabase } from 'expo-sqlite';
import Storage from 'expo-sqlite/kv-store';

import type { Bandit } from '@/ambient/bandit';
import type { Decision, Response } from '@/ambient/decisions';
import { distance, PLACE_RADIUS_M, type ConfirmedLabel, type Sample } from '@/ambient/places';

// What the Ambient Intelligence component keeps on the device, in its own SQLite file: the
// decision log, the responses, the location samples places are learned from (kept four weeks),
// the labels the user confirmed and the learned policy's state. None of it leaves the device
// except the log, when the user exports it.

export type AmbientStore = {
  hasDecision(updateId: string): boolean;
  /** Adds a decision unless its update has one; says whether it did. */
  addDecision(decision: Decision): boolean;
  /** Decisions made since `since`, latest first. */
  decisions(since: string): Decision[];
  unsettled(): Decision[];
  /** The decisions on an Event's updates. */
  decisionsOf(eventId: string): Decision[];
  settle(updateId: string, reward: number, at: string): void;
  /** Removes what replays decided on updates filed after `moment`, with the responses to them,
   * and returns those decisions. */
  forgetReplayed(moment: string): Decision[];
  addResponse(response: Response): void;
  responses(updateIds: string[]): Response[];
  /** Every decision and response, for the export. */
  everything(): { decisions: Decision[]; responses: Response[] };
  /** The learned policy's state, kept apart for replays so that they never train the live one. */
  bandit(replay: boolean): Bandit | null;
  saveBandit(replay: boolean, bandit: Bandit): void;
  addSamples(samples: Sample[]): void;
  samples(since: number): Sample[];
  labels(): ConfirmedLabel[];
  setLabel(label: ConfirmedLabel): void;
};

const SAMPLE_DAYS = 28;

const listeners = new Set<() => void>();
let announcing = false;

/** Calls `listener` after the decisions or the responses change, once for changes made together;
 * returns how to stop. */
export function onDecisionsChange(listener: () => void): () => void {
  listeners.add(listener);
  return () => void listeners.delete(listener);
}

function changed(): void {
  if (announcing) return;
  announcing = true;
  queueMicrotask(() => {
    announcing = false;
    for (const listener of listeners) listener();
  });
}

let database: SQLiteDatabase | null = null;

function open(): SQLiteDatabase {
  if (database !== null) return database;
  database = openDatabaseSync('ambient.db');
  database.execSync(`
    PRAGMA journal_mode = WAL;
    CREATE TABLE IF NOT EXISTS decisions (
      update_id TEXT PRIMARY KEY, event_id TEXT NOT NULL, decided_at TEXT NOT NULL,
      settled INTEGER NOT NULL DEFAULT 0, record TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS responses (
      id INTEGER PRIMARY KEY AUTOINCREMENT, update_id TEXT NOT NULL, at TEXT NOT NULL,
      kind TEXT NOT NULL, source TEXT NOT NULL
    );
    CREATE TABLE IF NOT EXISTS samples (
      at INTEGER NOT NULL, latitude REAL NOT NULL, longitude REAL NOT NULL, accuracy REAL
    );
    CREATE TABLE IF NOT EXISTS labels (latitude REAL NOT NULL, longitude REAL NOT NULL, label TEXT NOT NULL);
    CREATE INDEX IF NOT EXISTS responses_update ON responses (update_id);
    CREATE INDEX IF NOT EXISTS decisions_event ON decisions (event_id);
    CREATE INDEX IF NOT EXISTS samples_at ON samples (at);
  `);
  return database;
}

const parse = (rows: { record: string }[]): Decision[] =>
  rows.map((row) => JSON.parse(row.record) as Decision);

export const store: AmbientStore = {
  hasDecision(updateId) {
    return open().getFirstSync('SELECT 1 FROM decisions WHERE update_id = ?', updateId) !== null;
  },
  addDecision(decision) {
    const result = open().runSync(
      'INSERT OR IGNORE INTO decisions (update_id, event_id, decided_at, record) VALUES (?, ?, ?, ?)',
      decision.updateId,
      decision.eventId,
      decision.decidedAt,
      JSON.stringify(decision)
    );
    if (result.changes > 0) changed();
    return result.changes > 0;
  },
  decisions(since) {
    return parse(
      open().getAllSync<{ record: string }>(
        'SELECT record FROM decisions WHERE decided_at >= ? ORDER BY decided_at DESC',
        since
      )
    );
  },
  decisionsOf(eventId) {
    return parse(
      open().getAllSync<{ record: string }>(
        'SELECT record FROM decisions WHERE event_id = ?',
        eventId
      )
    );
  },
  unsettled() {
    return parse(
      open().getAllSync<{ record: string }>('SELECT record FROM decisions WHERE settled = 0')
    );
  },
  settle(updateId, reward, at) {
    const db = open();
    const row = db.getFirstSync<{ record: string }>(
      'SELECT record FROM decisions WHERE update_id = ?',
      updateId
    );
    if (row === null) return;
    const settled: Decision = { ...(JSON.parse(row.record) as Decision), reward, settledAt: at };
    db.runSync(
      'UPDATE decisions SET settled = 1, record = ? WHERE update_id = ?',
      JSON.stringify(settled),
      updateId
    );
    changed();
  },
  forgetReplayed(moment) {
    const db = open();
    const after = Date.parse(moment);
    const forgotten = parse(
      db.getAllSync<{ record: string }>('SELECT record FROM decisions')
    ).filter((decision) => decision.replay && Date.parse(decision.updateAt) > after);
    db.withTransactionSync(() => {
      for (const { updateId } of forgotten) {
        db.runSync('DELETE FROM decisions WHERE update_id = ?', updateId);
        db.runSync('DELETE FROM responses WHERE update_id = ?', updateId);
      }
    });
    if (forgotten.length) changed();
    return forgotten;
  },
  addResponse(response) {
    open().runSync(
      'INSERT INTO responses (update_id, at, kind, source) VALUES (?, ?, ?, ?)',
      response.updateId,
      response.at,
      response.kind,
      response.source
    );
    changed();
  },
  responses(updateIds) {
    if (!updateIds.length) return [];
    return open().getAllSync<Response>(
      `SELECT update_id AS updateId, at, kind, source FROM responses
       WHERE update_id IN (${updateIds.map(() => '?').join(', ')}) ORDER BY at`,
      ...updateIds
    );
  },
  everything() {
    const db = open();
    return {
      decisions: parse(
        db.getAllSync<{ record: string }>('SELECT record FROM decisions ORDER BY decided_at')
      ),
      responses: db.getAllSync<Response>(
        'SELECT update_id AS updateId, at, kind, source FROM responses ORDER BY at'
      ),
    };
  },
  bandit(replay) {
    const saved = Storage.getItemSync(banditKey(replay));
    return saved ? (JSON.parse(saved) as Bandit) : null;
  },
  saveBandit(replay, bandit) {
    Storage.setItemSync(banditKey(replay), JSON.stringify(bandit));
  },
  addSamples(samples) {
    const db = open();
    db.withTransactionSync(() => {
      for (const sample of samples) {
        db.runSync(
          'INSERT INTO samples (at, latitude, longitude, accuracy) VALUES (?, ?, ?, ?)',
          sample.at,
          sample.latitude,
          sample.longitude,
          sample.accuracy
        );
      }
      db.runSync('DELETE FROM samples WHERE at < ?', Date.now() - SAMPLE_DAYS * 86_400_000);
    });
  },
  samples(since) {
    return open().getAllSync<Sample>(
      'SELECT at, latitude, longitude, accuracy FROM samples WHERE at >= ? ORDER BY at',
      since
    );
  },
  labels() {
    return open().getAllSync<ConfirmedLabel>('SELECT latitude, longitude, label FROM labels');
  },
  setLabel(label) {
    const db = open();
    // A new label replaces any the user gave the same place before.
    const kept = this.labels().filter((other) => distance(other, label) > PLACE_RADIUS_M);
    db.withTransactionSync(() => {
      db.runSync('DELETE FROM labels');
      for (const item of [...kept, label]) {
        db.runSync(
          'INSERT INTO labels (latitude, longitude, label) VALUES (?, ?, ?)',
          item.latitude,
          item.longitude,
          item.label
        );
      }
    });
  },
};

function banditKey(replay: boolean): string {
  return replay ? 'ambient.bandit.replay' : 'ambient.bandit.live';
}

/** How long location samples are kept. */
export const SAMPLE_WINDOW_MS = SAMPLE_DAYS * 86_400_000;
