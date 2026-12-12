import { formatDate, formatMoment } from '@disprop/shared';
import { useState } from 'react';

import { useStatus } from '@/api/hooks';
import { AsOfBanner } from '@/components/as-of-banner';
import { ActionButton, Field } from '@/components/form';
import { QueryState } from '@/components/query-state';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { momentText, parseMoment } from '@/settings/moment';
import { useSettings } from '@/settings/settings';
import { runUpdateCheck } from '@/updates/run';

export default function SettingsScreen() {
  const { connection, setConnection, asOf, setAsOf } = useSettings();
  const [baseUrl, setBaseUrl] = useState(connection?.baseUrl ?? '');
  const [token, setToken] = useState('');
  const [moment, setMoment] = useState(asOf ? momentText(asOf) : '');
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
        <Row label={asOf ? `As of ${formatMoment(asOf)}` : 'Following the present'} />
        <Field
          label="Replay as of (local time)"
          value={moment}
          onChangeText={setMoment}
          placeholder="2022-05-02 08:00"
        />
        <ActionButton
          title="Replay this moment"
          disabled={parsed === null}
          onPress={() => setAsOf(parsed)}
        />
        <ActionButton title="Follow the present" disabled={!asOf} onPress={() => setAsOf(null)} />
      </Section>
      <Section
        title="Notifications"
        note={
          checked ??
          'Releases at held and watched companies notify at once; context-aware delivery comes later.'
        }>
        <ActionButton
          title="Check for updates now"
          disabled={!connection}
          onPress={() =>
            void runUpdateCheck()
              .then((notified) => setChecked(`${notified.length} new since the last check.`))
              .catch((error: Error) => setChecked(error.message))
          }
        />
      </Section>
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
