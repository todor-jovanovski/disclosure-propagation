import { eventName, formatDate, formatMoment, type components } from '@disprop/shared';
import { Stack, router, useLocalSearchParams } from 'expo-router';
import { Linking } from 'react-native';

import { useEvent } from '@/api/hooks';
import { AsOfBanner } from '@/components/as-of-banner';
import { partnerRows } from '@/components/partner-rows';
import { QueryState } from '@/components/query-state';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';

type Detail = components['schemas']['EventDetail'];

export default function EventScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const event = useEvent(id);
  return (
    <Screen refreshing={event.isRefetching} onRefresh={() => void event.refetch()}>
      <AsOfBanner />
      <QueryState query={event}>{(data) => <EventSections detail={data} />}</QueryState>
    </Screen>
  );
}

function EventSections({ detail }: { detail: Detail }) {
  const { event } = detail;
  const company = event.company;
  return (
    <>
      <Stack.Screen options={{ title: company.symbol ?? 'Event' }} />
      <Section title={eventName(event)}>
        <Row
          label={company.symbol ?? `CIK ${company.cik}`}
          detail={company.name ?? undefined}
          onPress={() => router.push(`/company/${company.cik}`)}
        />
        <Row label="Event date" value={formatDate(event.event_date)} />
        <Row
          label="Day 0"
          detail="The first session that could react"
          value={formatDate(event.day0)}
        />
        {event.window_end !== event.day0 ? (
          <Row label="Announcement window ends" value={formatDate(event.window_end)} />
        ) : null}
      </Section>
      <Section title="Disclosures" note="Each opens its filing on EDGAR.">
        {event.disclosures.map((disclosure) => (
          <Row
            key={disclosure.accession}
            label={`Items ${disclosure.items.join(', ')}`}
            detail={`Accepted ${formatMoment(disclosure.accepted_at)}`}
            onPress={() => void Linking.openURL(disclosure.url)}
          />
        ))}
      </Section>
      <Section title="Shock card">
        <TextRow>
          The disclosure’s content, typed with verbatim quotes, appears here once the language model
          has read it; then the companies it spreads to, with their ranges and the filing evidence
          behind each link.
        </TextRow>
      </Section>
      {detail.moves_with.length ? (
        <Section
          title={`Moves with ${company.symbol ?? ''}`.trim()}
          note="A return correlation, not a company link: it says nothing of how this disclosure spreads.">
          {partnerRows(detail.moves_with)}
        </Section>
      ) : null}
    </>
  );
}
