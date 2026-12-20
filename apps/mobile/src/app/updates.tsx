import { router } from 'expo-router';

import type { InboxItem } from '@/ambient/inbox';
import type { Mode } from '@/ambient/policies';
import { useInbox } from '@/ambient/use-inbox';
import { Chip, Chips } from '@/components/chip';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import type { ThemeColor } from '@/constants/theme';

const MODE_NAMES: Record<Mode, string> = {
  notify: 'Notified',
  digest: 'Digest',
  widget: 'Widget',
};
const MODE_COLORS: Record<Mode, ThemeColor> = {
  notify: 'accent',
  digest: 'earnings',
  widget: 'textSecondary',
};

const time = new Intl.DateTimeFormat(undefined, {
  weekday: 'short',
  hour: '2-digit',
  minute: '2-digit',
});

/** The updates of the past week as the delivery policy delivered them: those waiting on the widget
 * and in the Digest, the next Digest's, and the rest. Opening one opens its Event. */
export default function UpdatesScreen() {
  const { items, refresh } = useInbox();
  const waiting = items.filter(
    (item) => item.delivered && !item.opened && item.decision.mode !== 'notify'
  );
  const coming = items.filter((item) => !item.delivered);
  const rest = items.filter((item) => !waiting.includes(item) && !coming.includes(item));
  return (
    <Screen onRefresh={async () => refresh()}>
      {items.length === 0 ? (
        <Section>
          <TextRow>
            Updates about your companies appear here as they arrive: urgent ones notify you, others
            wait for the Digest or on the widget, depending on what you are doing.
          </TextRow>
        </Section>
      ) : null}
      <UpdateSection title="Waiting for you" items={waiting} />
      <UpdateSection title="In the next Digest" items={coming} />
      <UpdateSection title="Earlier" items={rest} />
    </Screen>
  );
}

function UpdateSection({ title, items }: { title: string; items: InboxItem[] }) {
  if (!items.length) return null;
  return (
    <Section title={title}>
      {items.map(({ decision, opened }) => (
        <Row
          key={decision.updateId}
          label={decision.title}
          detail={`${decision.mode === 'digest' ? 'Digest of' : 'Arrived'} ${time.format(new Date(decision.deliveredAt))}${opened ? ' · opened' : ''}`}
          accessory={
            <Chips>
              <Chip label={MODE_NAMES[decision.mode]} color={MODE_COLORS[decision.mode]} />
            </Chips>
          }
          value={`Urgency ${decision.urgency.toFixed(2)}`}
          onPress={() =>
            router.push({
              pathname: '/event/[id]',
              params: {
                id: decision.eventId,
                source: decision.mode === 'notify' ? 'app' : decision.mode,
              },
            })
          }
        />
      ))}
    </Section>
  );
}
