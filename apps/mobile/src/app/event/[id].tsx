import {
  MATERIAL_KIND_NAMES,
  companySymbol,
  displayName,
  eventName,
  type components,
} from '@disprop/shared';
import { Stack, router, useLocalSearchParams } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import { useEvent } from '@/api/hooks';
import { AsOfBanner } from '@/components/as-of-banner';
import { Chip, Chips } from '@/components/chip';
import { Monogram } from '@/components/monogram';
import { partnerRows } from '@/components/partner-rows';
import { QueryState } from '@/components/query-state';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';
import { Timeline } from '@/components/timeline';
import { Spacing } from '@/constants/theme';
import { timeline } from '@/events/timeline';

type Detail = components['schemas']['EventDetail'];

export default function EventScreen() {
  const { id } = useLocalSearchParams<{ id: string }>();
  const event = useEvent(id);
  return (
    <Screen onRefresh={() => event.refetch()}>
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
      <Stack.Screen options={{ title: companySymbol(company) }} />
      <Section>
        <View style={styles.header}>
          <ThemedText type="title">{eventName({ ...event, material_kinds: [] })}</ThemedText>
          {event.material_kinds.length ? (
            <Chips>
              {event.material_kinds.map((kind) => (
                <Chip key={kind} label={MATERIAL_KIND_NAMES[kind] ?? kind} color="material" />
              ))}
            </Chips>
          ) : null}
        </View>
        <Row
          leading={<Monogram company={company} />}
          label={companySymbol(company)}
          detail={displayName(company)}
          onPress={() => router.push(`/company/${company.cik}`)}
        />
      </Section>
      <Section
        title="Timeline"
        note="Each filing opens on EDGAR. Day 0 is the first session that could react to the disclosure.">
        <Timeline steps={timeline(event)} />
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
          title={`Moves with ${companySymbol(company)}`}
          note="A return correlation, not a company link: it says nothing of how this disclosure spreads.">
          {partnerRows(detail.moves_with)}
        </Section>
      ) : null}
    </>
  );
}

const styles = StyleSheet.create({
  header: { padding: Spacing.three, gap: Spacing.two },
});
