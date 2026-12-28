import { useState } from 'react';

import { useStatus } from '@/api/hooks';
import { ActionButton, Field } from '@/components/form';
import { Row } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { useSettings } from '@/settings/settings';

export default function ConnectionScreen() {
  const { connection, setConnection } = useSettings();
  const [baseUrl, setBaseUrl] = useState(connection?.baseUrl ?? '');
  const [token, setToken] = useState('');
  const status = useStatus();
  const state = status.isError
    ? { value: 'Failing', detail: status.error.message }
    : status.data
      ? { value: 'Connected', detail: `Version ${status.data.api_version} of the API` }
      : { value: 'Checking', detail: undefined };
  return (
    <Screen onRefresh={() => status.refetch()}>
      {connection ? (
        <Section>
          <Row label="Your server" detail={state.detail} fullDetail value={state.value} />
        </Section>
      ) : null}
      <Section note="On the server, “disprop api pair” prints a link that fills in both.">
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
          primary
          title={connection ? 'Save' : 'Connect'}
          disabled={!baseUrl || !(token || connection)}
          onPress={() => {
            setConnection({ baseUrl, token: token || connection!.token });
            setToken('');
          }}
        />
      </Section>
    </Screen>
  );
}
