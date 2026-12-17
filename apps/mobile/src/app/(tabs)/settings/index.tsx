import { formatDate, formatMoment, type components } from '@disprop/shared';
import { useState } from 'react';

import { DeliverySettings } from '@/ambient/delivery-settings';
import { useStatus } from '@/api/hooks';
import { AsOfBanner } from '@/components/as-of-banner';
import { ActionButton, Field } from '@/components/form';
import { QueryState } from '@/components/query-state';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { momentText, parseMoment } from '@/settings/moment';
import { useSettings } from '@/settings/settings';
import { readPushSetup, type PushSetup } from '@/updates/push';
import { runUpdateCheck } from '@/updates/run';

type LiveStatus = components['schemas']['LiveStatus'];

// What the latest registration for the live pipeline's pushes means for when updates arrive.
const PUSH_NOTES: Record<PushSetup, string> = {
  registered: 'The live pipeline wakes the app when filings arrive.',
  'no project':
    'Pushes from the live pipeline need the app built with an Expo project; until then it checks ' +
    'when the system lets it.',
  'not connected': '',
  failed: 'Registering for pushes failed, so the app checks when the system lets it.',
};

export default function SettingsScreen() {
  const { connection, setConnection, asOf, replay, setReplay } = useSettings();
  const [baseUrl, setBaseUrl] = useState(connection?.baseUrl ?? '');
  const [token, setToken] = useState('');
  const [moment, setMoment] = useState(replay ? momentText(replay.moment) : '');
  const parsed = parseMoment(moment);
  const status = useStatus();
  const [checked, setChecked] = useState<string | null>(null);

  return (
    <Screen onRefresh={() => status.refetch()}>
      <AsOfBanner />
      <Section
        title="API"
        note="The API runs on the in-house machine and is reached over the private network.">
        <Field
          label="Address"
          value={baseUrl}
          onChangeText={setBaseUrl}
          placeholder="http://192.168.1.20:8000"
          keyboardType="url"
        />
        <Field
          label="Device token"
          value={token}
          onChangeText={setToken}
          placeholder={connection ? 'Saved; enter a new one to replace it' : 'DISPROP_API_TOKEN'}
          secureTextEntry
        />
        <ActionButton
          title="Save"
          disabled={!baseUrl || !(token || connection)}
          onPress={() => setConnection({ baseUrl, token: token || connection!.token })}
        />
      </Section>
      <Section
        title="Moment"
        note="Replaying a past moment shows only what was known then, as the leakage tests check.">
        <Row
          label={asOf ? `As of ${formatMoment(asOf)}` : 'Following the present'}
          detail={replay?.runningSince ? 'The clock runs from the replayed moment.' : undefined}
        />
        <Field
          label="Replay as of (local time)"
          value={moment}
          onChangeText={setMoment}
          placeholder="2022-05-02 08:00"
        />
        <ActionButton
          title="Replay this moment"
          disabled={parsed === null}
          onPress={() => setReplay(parsed)}
        />
        <ActionButton
          title="Run the clock from this moment"
          disabled={parsed === null}
          onPress={() => setReplay(parsed, true)}
        />
        <ActionButton title="Follow the present" disabled={!asOf} onPress={() => setReplay(null)} />
      </Section>
      <Section
        title="Notifications"
        note={
          checked ??
          'Updates come from releases at held and watched companies and at the companies linked to ' +
            'the holdings, and reach you as Delivery below decides. ' +
            PUSH_NOTES[readPushSetup() ?? 'not connected']
        }>
        <ActionButton
          title="Check for updates now"
          disabled={!connection}
          onPress={() =>
            void runUpdateCheck('manual')
              .then((decisions) => setChecked(`${decisions.length} new since the last check.`))
              .catch((error: Error) => setChecked(error.message))
          }
        />
      </Section>
      <DeliverySettings />
      <QueryState query={status}>
        {(data) => (
          <>
            <Section title="Data">
              <Row
                label="Prices through"
                value={data.prices_through ? formatDate(data.prices_through) : 'None'}
              />
              <Row
                label="Filings through"
                value={data.filings_through ? formatMoment(data.filings_through) : 'None'}
              />
              <Row label="Published" value={formatMoment(data.serving.published_at)} />
              <Row
                label="Live updates"
                detail={liveDetail(data.live)}
                value={data.live?.polled_at ? formatMoment(data.live.polled_at) : 'Not running'}
              />
              <Row
                label="Model version"
                detail="Baseline ranges; no Research model outputs yet"
                value={`${data.serving.code_commit?.slice(0, 7) ?? 'unknown'}${data.serving.code_dirty ? '+' : ''}`}
              />
            </Section>
            <Section title="Data notes">
              {data.notes.map((note) => (
                <TextRow key={note}>{note}</TextRow>
              ))}
            </Section>
          </>
        )}
      </QueryState>
    </Screen>
  );
}

/** What the live pipeline's status row says under its latest poll: why it fails, if it does. */
function liveDetail(live: LiveStatus | null | undefined): string | undefined {
  if (!live) return undefined;
  if (live.error) return live.error;
  if (live.push_error) return `The latest push reached no device: ${live.push_error}`;
  return live.polled_at ? 'EDGAR last checked' : undefined;
}
