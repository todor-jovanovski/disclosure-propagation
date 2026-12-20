import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';
import { Switch, StyleSheet, View } from 'react-native';

import { exportLog } from '@/ambient/export';
import type { Label } from '@/ambient/places';
import type { PolicyName } from '@/ambient/policies';
import {
  parseTime,
  readPreferences,
  savePreferences,
  type Preferences,
  type Sensor,
} from '@/ambient/preferences';
import { allowCalendar } from '@/ambient/sensing/calendar';
import { places, startLearningPlaces, stopLearningPlaces } from '@/ambient/sensing/location';
import { allowMotion } from '@/ambient/sensing/motion';
import { store } from '@/ambient/store';
import { ActionButton, Choice, Field } from '@/components/form';
import { Row, TextRow } from '@/components/row';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';

const POLICIES: { value: PolicyName; label: string }[] = [
  { value: 'always', label: 'Always notify' },
  { value: 'rules', label: 'Rules' },
  { value: 'learned', label: 'Learned' },
];
const POLICY_NOTES: Record<PolicyName, string> = {
  always: 'Every update notifies at once.',
  rules:
    'Urgent updates notify; others notify when you seem receptive, and otherwise wait for the ' +
    'Digest or show only on the widget. A small share is delivered at random, so that other ' +
    'policies can be compared on the log.',
  learned:
    'A contextual bandit learns from your responses which delivery suits which moment, starting ' +
    'from what the rules taught it; urgent updates always notify.',
};
const SENSORS: { sensor: Sensor; label: string; detail: string }[] = [
  { sensor: 'motion', label: 'Motion', detail: 'Whether you are still, walking or driving.' },
  {
    sensor: 'location',
    label: 'Places',
    detail:
      'Learns your home and work from where you spend your time; locations stay on the phone.',
  },
  { sensor: 'calendar', label: 'Calendar', detail: 'Whether an event keeps you busy now.' },
];
const ALLOW: Record<Sensor, () => Promise<boolean>> = {
  motion: allowMotion,
  location: startLearningPlaces,
  calendar: allowCalendar,
};
const LABELS: { value: Label; label: string }[] = [
  { value: 'home', label: 'Home' },
  { value: 'work', label: 'Work' },
  { value: 'other', label: 'Other' },
];

/** Settings for context-aware delivery (spec 16.1 and 16.2): the policy, quiet hours, the Digest's
 * times, the sensors, the learned places, and the decision log's export. */
export function DeliverySettings() {
  const [preferences, setPreferences] = useState(readPreferences);
  const [quietStart, setQuietStart] = useState(preferences.quietStart);
  const [quietEnd, setQuietEnd] = useState(preferences.quietEnd);
  const [digestTimes, setDigestTimes] = useState(preferences.digestTimes.join(', '));
  const [note, setNote] = useState<string | null>(null);
  const save = (next: Preferences) => {
    savePreferences(next);
    setPreferences(next);
    refresh(next);
  };
  const times = digestTimes.split(',').map(parseTime);
  const quiet = [parseTime(quietStart), parseTime(quietEnd)];
  const valid = !times.includes(null) && !quiet.includes(null);
  const [known, setKnown] = useState(() => readKnown(preferences));
  const refresh = (next: Preferences) => setKnown(readKnown(next));
  // The tab stays mounted, so the log's counts and the places are read again whenever it shows.
  useFocusEffect(useCallback(() => setKnown(readKnown(readPreferences())), []));
  const { learned, decisions, settled } = known;

  async function toggle(sensor: Sensor, on: boolean) {
    const allowed = on ? await ALLOW[sensor]() : true;
    if (!on && sensor === 'location') await stopLearningPlaces();
    setNote(on && !allowed ? `The ${sensor} permission was not given.` : null);
    save({ ...preferences, sensors: { ...preferences.sensors, [sensor]: on && allowed } });
  }

  return (
    <>
      <Section title="Delivery" note={POLICY_NOTES[preferences.policy]}>
        <Choice
          label="Policy"
          options={POLICIES}
          value={preferences.policy}
          onChange={(policy) => save({ ...preferences, policy })}
        />
        <View style={styles.pair}>
          <View style={styles.half}>
            <Field label="Quiet from" value={quietStart} onChangeText={setQuietStart} />
          </View>
          <View style={styles.half}>
            <Field label="Quiet until" value={quietEnd} onChangeText={setQuietEnd} />
          </View>
        </View>
        <Field label="Digest times" value={digestTimes} onChangeText={setDigestTimes} />
        <ActionButton
          title="Save the times"
          disabled={!valid}
          onPress={() =>
            save({
              ...preferences,
              quietStart: quiet[0]!,
              quietEnd: quiet[1]!,
              digestTimes: [...new Set(times as string[])].sort(),
            })
          }
        />
      </Section>
      <Section
        title="Context"
        note={
          note ?? 'What the phone senses stays on it; the log keeps only what the policy read.'
        }>
        {SENSORS.map(({ sensor, label, detail }) => (
          <Row
            key={sensor}
            label={label}
            detail={detail}
            fullDetail
            value={
              <Switch
                accessibilityLabel={label}
                value={preferences.sensors[sensor]}
                onValueChange={(on) => void toggle(sensor, on)}
              />
            }
          />
        ))}
      </Section>
      {preferences.sensors.location ? (
        <Section
          title="Places"
          note="Learned from the past four weeks; a label you choose is kept when they are learned again.">
          {learned.length === 0 ? (
            <TextRow>No places yet: a place appears once you have stayed there a while.</TextRow>
          ) : (
            learned.map((place) => (
              <View key={`${place.latitude},${place.longitude}`} style={styles.place}>
                <ThemedText type="small" themeColor="textSecondary">
                  {Math.round(place.hours.night)} h at night, {Math.round(place.hours.workday)} h on
                  workdays
                </ThemedText>
                <Choice
                  label={place.confirmed ? 'Your label' : 'Learned label'}
                  options={LABELS}
                  value={place.label}
                  onChange={(label) => {
                    store.setLabel({ latitude: place.latitude, longitude: place.longitude, label });
                    refresh(preferences);
                  }}
                />
              </View>
            ))
          )}
        </Section>
      ) : null}
      <Section
        title="Decision log"
        note="For the evaluation: every delivery decision with its context and your responses.">
        <Row label="Decisions" value={String(decisions)} valueDetail={`${settled} settled`} />
        <ActionButton
          title="Export the log"
          disabled={!decisions}
          onPress={() => void exportLog(new Date()).catch((error: Error) => setNote(error.message))}
        />
      </Section>
    </>
  );
}

/** What the device has learned and logged, read when the section opens or changes. */
function readKnown(preferences: Preferences) {
  const { decisions } = store.everything();
  return {
    learned: preferences.sensors.location ? places(Date.now()) : [],
    decisions: decisions.length,
    settled: decisions.filter((decision) => decision.reward !== null).length,
  };
}

const styles = StyleSheet.create({
  pair: { flexDirection: 'row' },
  half: { flex: 1 },
  place: { paddingVertical: Spacing.one, paddingHorizontal: Spacing.three, gap: Spacing.one },
});
