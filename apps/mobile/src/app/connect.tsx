import { Stack, router, useLocalSearchParams } from 'expo-router';

import { Answer } from '@/components/answer';
import { ActionButton } from '@/components/form';
import { Row } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { useSettings } from '@/settings/settings';

/** Opened by the pairing link that `disprop api pair` prints: asks before connecting to the API it
 * names, since a link can name any server. */
export default function ConnectScreen() {
  const { url, token } = useLocalSearchParams<{ url?: string; token?: string }>();
  const { setConnection } = useSettings();
  const valid = Boolean(url && token && /^https?:\/\//.test(url));
  return (
    <Screen>
      <Stack.Screen options={{ title: 'Connect' }} />
      <Answer
        detail={
          valid
            ? 'The app will send its requests and your holdings to this address.'
            : 'Ask your server for a new one with “disprop api pair”.'
        }>
        {valid ? 'Connect to this server?' : 'This link names no server.'}
      </Answer>
      <Section>
        {url ? <Row label={url} /> : null}
        <ActionButton
          primary
          title="Connect"
          disabled={!valid}
          onPress={() => {
            setConnection({ baseUrl: url!, token: token! });
            router.replace('/portfolio');
          }}
        />
        <ActionButton title="Cancel" onPress={() => router.replace('/portfolio')} />
      </Section>
    </Screen>
  );
}
