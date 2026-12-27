import { formatMoment } from '@disprop/shared';
import { router } from 'expo-router';

import { readPreferences } from '@/ambient/preferences';
import type { PolicyName } from '@/ambient/policies';
import { useStatus } from '@/api/hooks';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { useSettings } from '@/settings/settings';

const POLICIES: Record<PolicyName, string> = {
  always: 'Every update notifies you at once',
  rules: 'Updates come when they matter and you can look',
  learned: 'Learns from how you answer',
};

/** The settings, each on a page of its own, with what each is set to; the live system's problems
 * come first when it has any. */
export default function SettingsScreen() {
  const { connection, asOf } = useSettings();
  const status = useStatus();
  const alerts = status.data?.alerts ?? [];
  return (
    <Screen onRefresh={() => status.refetch()}>
      {alerts.length ? (
        <Section title="Needs a look">
          {alerts.map((alert) => (
            <TextRow key={alert}>{alert}</TextRow>
          ))}
        </Section>
      ) : null}
      <Section>
        <Row
          label="Holdings"
          detail="What you hold and watch"
          onPress={() => router.push('/holdings')}
        />
        <Row
          label="Delivery"
          detail={POLICIES[readPreferences().policy]}
          onPress={() => router.push('/settings/delivery')}
        />
      </Section>
      <Section>
        <Row
          label="Connection"
          detail={connection ? connection.baseUrl : 'Not connected'}
          onPress={() => router.push('/settings/connection')}
        />
        <Row
          label="Replay"
          detail={asOf ? `Replaying ${formatMoment(asOf)}` : 'Following the present'}
          onPress={() => router.push('/settings/replay')}
        />
        <Row
          label="Data and models"
          detail="What the numbers rest on, and how fresh they are"
          onPress={() => router.push('/settings/data')}
        />
      </Section>
      <Section note="Disprop is research software. Its ranges and forecasts are research outputs, not investment advice." />
    </Screen>
  );
}
