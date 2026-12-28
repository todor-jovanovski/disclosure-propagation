import {
  CHANNEL_NAMES,
  ROLE_NAMES,
  companySymbol,
  shortName,
  formatMoney,
  formatReturn,
  formatShortDate,
  formatSignedMoney,
  formatWeight,
  type components,
} from '@disprop/shared';
import { router } from 'expo-router';
import { StyleSheet, View } from 'react-native';

import { useExposure, usePortfolio } from '@/api/hooks';
import { Answer } from '@/components/answer';
import { AsOfBanner } from '@/components/as-of-banner';
import { BalanceRow } from '@/components/balance';
import { Chip, Chips } from '@/components/chip';
import { ROLE_COLORS } from '@/components/link-rows';
import { Monogram } from '@/components/monogram';
import { QueryState } from '@/components/query-state';
import { Row } from '@/components/row';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';
import { Radius, Spacing } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

type Exposure = components['schemas']['Exposure'];
type Source = components['schemas']['ExposureSource'];

const PATHS = 3;

/** Hidden exposure: what reaches the portfolio through companies the user does not hold. */
export default function ExposureScreen() {
  const exposure = useExposure();
  const portfolio = usePortfolio();
  return (
    <Screen onRefresh={() => Promise.all([exposure.refetch(), portfolio.refetch()])}>
      <AsOfBanner />
      <QueryState query={exposure}>
        {(data) => <ExposureSections exposure={data} value={portfolio.data?.value ?? null} />}
      </QueryState>
    </Screen>
  );
}

function ExposureSections({ exposure, value }: { exposure: Exposure; value: number | null }) {
  const { sources, channels } = exposure;
  const widest = Math.max(0, ...sources.map((source) => source.reach));
  const largest = Math.max(
    0,
    ...channels.flatMap((channel) => [channel.favorable, -channel.unfavorable])
  );
  return (
    <>
      <Answer
        detail={
          'Companies you do not hold can still move what you do: a customer, a supplier or a ' +
          'competitor of a holding, each link stated in a filing.'
        }>
        {exposureAnswer(exposure, value)}
      </Answer>
      {channels.length ? (
        <Section
          title="By what the disclosures say"
          lead="The expected effect on your portfolio of releases still playing out elsewhere.">
          <View style={styles.channels}>
            {channels.map((channel) => (
              <BalanceRow
                key={channel.channel}
                label={CHANNEL_NAMES[channel.channel]}
                negative={-channel.unfavorable}
                positive={channel.favorable}
                most={largest}
                format={formatReturn}
              />
            ))}
          </View>
        </Section>
      ) : null}
      {sources.length ? (
        <Section
          title="Who can reach you"
          lead="The bar is the share of your portfolio’s daily range each could move.">
          {sources.map((source) => (
            <SourceRow key={source.company.cik} source={source} widest={widest} value={value} />
          ))}
        </Section>
      ) : null}
    </>
  );
}

function exposureAnswer(exposure: Exposure, value: number | null): string {
  const { sources, favorable, unfavorable } = exposure;
  if (!sources.length) return exposure.note ?? 'No company outside your portfolio reaches it.';
  const net = (favorable ?? 0) + (unfavorable ?? 0);
  if (exposure.kind === 'impact' && net !== 0) {
    const size = Math.abs(net);
    const amount = value ? formatMoney(size * value) : formatReturn(size).replace('+', '');
    const effect = net > 0 ? `add ${amount} to` : `take ${amount} from`;
    return `Releases at companies you do not hold are expected to ${effect} your portfolio.`;
  }
  const [first] = sources;
  return sources.length === 1
    ? `${shortName(first.company)} is the one company you do not hold that can move your portfolio.`
    : `${shortName(first.company)} can move your portfolio more than any other company you do not hold.`;
}

function SourceRow({
  source,
  widest,
  value,
}: {
  source: Source;
  widest: number;
  value: number | null;
}) {
  const theme = useTheme();
  const next = source.next_event;
  const shown = source.paths.slice(0, PATHS);
  return (
    <Row
      leading={<Monogram company={source.company} />}
      label={shortName(source.company)}
      detail={
        next
          ? `Reports ${next.estimated ? 'about ' : ''}${formatShortDate(next.release_date)}`
          : undefined
      }
      accessory={
        <Chips>
          {shown.map((path) => (
            <Chip
              key={`${path.holding.cik}-${path.role}`}
              label={`${ROLE_NAMES[path.role].one} of ${companySymbol(path.holding)}`}
              color={ROLE_COLORS[path.role]}
            />
          ))}
          {source.paths.length > PATHS ? (
            <ThemedText type="caption" themeColor="textSecondary">
              {source.paths.length - PATHS} more
            </ThemedText>
          ) : null}
        </Chips>
      }
      value={
        source.expected !== null ? (
          <ThemedText type="value" themeColor={source.expected >= 0 ? 'upside' : 'downside'}>
            {formatReturn(source.expected)}
          </ThemedText>
        ) : (
          formatWeight(source.reach)
        )
      }
      valueDetail={
        source.expected !== null && value
          ? formatSignedMoney(source.expected * value)
          : source.expected !== null
            ? 'expected'
            : 'of your range'
      }
      below={
        <View style={[styles.track, { backgroundColor: theme.track }]}>
          <View
            style={[
              styles.reach,
              {
                width: `${widest ? (source.reach / widest) * 100 : 0}%`,
                backgroundColor: theme.range80,
              },
            ]}
          />
        </View>
      }
      onPress={() => router.push(`/company/${source.company.cik}`)}
    />
  );
}

const styles = StyleSheet.create({
  channels: { padding: Spacing.three, gap: Spacing.three },
  track: { height: 6, borderRadius: Radius.pill, overflow: 'hidden' },
  reach: { height: '100%', borderRadius: Radius.pill },
});
