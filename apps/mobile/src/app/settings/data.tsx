import { formatDate, formatMoment, type components } from '@disprop/shared';

import { useStatus } from '@/api/hooks';
import { QueryState } from '@/components/query-state';
import { Row, TextRow } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';

type LiveStatus = components['schemas']['LiveStatus'];

/** What the numbers rest on: how fresh the data are, which code and models made them, and what
 * they do and do not mean. */
export default function DataScreen() {
  const status = useStatus();
  return (
    <Screen onRefresh={() => status.refetch()}>
      <QueryState query={status}>
        {(data) => (
          <>
            <Section title="How fresh">
              <Row
                label="Prices through"
                value={data.prices_through ? formatDate(data.prices_through) : 'None'}
              />
              <Row
                label="Filings through"
                value={data.filings_through ? formatMoment(data.filings_through) : 'None'}
              />
              <Row
                label="Live updates"
                detail={liveDetail(data.live)}
                fullDetail
                value={data.live?.polled_at ? formatMoment(data.live.polled_at) : 'Not running'}
              />
            </Section>
            <Section title="What made it">
              <Row label="Published" value={formatMoment(data.serving.published_at)} />
              <Row
                label="Code"
                detail={data.serving.code_dirty ? 'With changes not committed' : undefined}
                value={data.serving.code_commit?.slice(0, 7) ?? 'Unknown'}
              />
            </Section>
            <Section title="What the numbers mean">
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

/** What the live pipeline's row says under its latest poll: why it fails, if it does. */
function liveDetail(live: LiveStatus | null | undefined): string | undefined {
  if (!live) return undefined;
  if (live.error) return live.error;
  if (live.push_error) return `The latest push reached no device: ${live.push_error}`;
  return live.polled_at ? 'When EDGAR was last checked' : undefined;
}
