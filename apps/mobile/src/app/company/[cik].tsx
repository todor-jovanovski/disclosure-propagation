import { formatDate, formatPrice, type components } from '@disprop/shared';
import { Stack, useLocalSearchParams } from 'expo-router';

import { useCompany } from '@/api/hooks';
import { AsOfBanner } from '@/components/as-of-banner';
import { eventRows } from '@/components/event-rows';
import { partnerRows } from '@/components/partner-rows';
import { QueryState } from '@/components/query-state';
import { rangeRows } from '@/components/ranges';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';

type Detail = components['schemas']['CompanyDetail'];

export default function CompanyScreen() {
  const { cik } = useLocalSearchParams<{ cik: string }>();
  const company = useCompany(Number(cik));
  return (
    <Screen refreshing={company.isRefetching} onRefresh={() => void company.refetch()}>
      <AsOfBanner />
      <QueryState query={company}>{(data) => <CompanySections detail={data} />}</QueryState>
    </Screen>
  );
}

function CompanySections({ detail }: { detail: Detail }) {
  const { company, price, next_event: next } = detail;
  const measuredOn = detail.moves_with[0]?.measured_on;
  return (
    <>
      <Stack.Screen options={{ title: company.symbol ?? company.name ?? '' }} />
      <Section>
        <Row label={company.name ?? `CIK ${company.cik}`} detail={detail.industry ?? undefined} />
        {price ? (
          <Row label="Close" detail={formatDate(price.session)} value={formatPrice(price.close)} />
        ) : null}
      </Section>
      <Section title="Ranges" note={detail.range_note}>
        {rangeRows(detail.ranges)}
      </Section>
      {next ? (
        <Section
          title="Next Earnings Event"
          note={next.estimated ? 'Estimated from the company’s reporting history.' : null}>
          <Row label={formatDate(next.release_date)} />
        </Section>
      ) : null}
      {detail.recent_events.length ? (
        <Section title="Recent Events">{eventRows(detail.recent_events, false)}</Section>
      ) : null}
      <Section title="Links">
        <TextRow>
          Customers, suppliers and competitors named in filings appear here once the company network
          is published.
        </TextRow>
      </Section>
      {detail.moves_with.length ? (
        <Section
          title="Moves with"
          note={
            `The companies whose daily returns moved most with this one’s over the year to ` +
            `${formatDate(measuredOn!)}. A return correlation, not a company link.`
          }>
          {partnerRows(detail.moves_with)}
        </Section>
      ) : null}
    </>
  );
}
