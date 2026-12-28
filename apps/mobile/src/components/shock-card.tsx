import {
  CHANNEL_NAMES,
  MAGNITUDE_NAMES,
  NOVELTY_NAMES,
  SCOPE_NAMES,
  channelMove,
  companySymbol,
  figureName,
  figurePeriod,
  formatFigure,
  formatGuidance,
  type Guidance,
  type ReportedFigure,
  type ShockStatement,
} from '@disprop/shared';
import { router } from 'expo-router';
import { Pressable, StyleSheet, View } from 'react-native';

import { BalanceRow } from '@/components/balance';
import { Chip, Chips } from '@/components/chip';
import { Quote } from '@/components/quote';
import { Row } from '@/components/row';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';

const TONE_COLORS = { positive: 'upside', negative: 'downside' } as const;

/** Each Channel the statements concern, with how many bear negatively on the Source to the left
 * of the axis and positively to the right, on one scale. */
export function ChannelBalance({
  statements,
  source,
}: {
  statements: ShockStatement[];
  source: string;
}) {
  const counts = new Map<ShockStatement['channel'], { positive: number; negative: number }>();
  for (const statement of statements) {
    const count = counts.get(statement.channel) ?? { positive: 0, negative: 0 };
    count[statement.tone] += 1;
    counts.set(statement.channel, count);
  }
  const ordered = [...counts].sort(
    ([, a], [, b]) => b.positive + b.negative - (a.positive + a.negative)
  );
  const most = Math.max(1, ...ordered.flatMap(([, count]) => [count.positive, count.negative]));
  return (
    <View style={styles.balance}>
      <ThemedText type="caption" themeColor="textSecondary">
        Claims that weigh against {source} to the left, for it to the right
      </ThemedText>
      {ordered.map(([channel, count]) => (
        <BalanceRow
          key={channel}
          label={CHANNEL_NAMES[channel]}
          negative={count.negative}
          positive={count.positive}
          most={most}
          format={(value) => String(Math.abs(value))}
        />
      ))}
    </View>
  );
}

/** A Shock statement: its typing, its quote as filed and the companies it names. */
export function StatementView({ statement }: { statement: ShockStatement }) {
  const tone = TONE_COLORS[statement.tone];
  const typing = [
    SCOPE_NAMES[statement.scope],
    statement.timing === 'realized' ? 'Realized' : 'Forward-looking',
  ]
    .concat(statement.stated_change ? [statement.stated_change] : [])
    .join(', ');
  return (
    <View style={styles.statement}>
      <Chips>
        <Chip label={channelMove(statement)} color={tone} />
        {statement.novelty ? (
          <Chip label={NOVELTY_NAMES[statement.novelty]} color="accent" />
        ) : null}
        {statement.magnitude !== 'minor' ? (
          <Chip label={MAGNITUDE_NAMES[statement.magnitude]} />
        ) : null}
      </Chips>
      {statement.subject.toLowerCase() !== CHANNEL_NAMES[statement.channel].toLowerCase() ? (
        <ThemedText type="strong">{capitalized(statement.subject)}</ThemedText>
      ) : null}
      <Quote text={statement.quote} color={tone} />
      <ThemedText type="caption" themeColor="textSecondary">
        {typing}
        {statement.masked ? '. Quoted as the model read it, with the company’s names masked' : ''}
      </ThemedText>
      {statement.counterparties.length ? (
        <Chips>
          {statement.counterparties.map((party) => {
            const company = party.company;
            const label = `Names ${company ? companySymbol(company) : party.name}, a ${party.role}`;
            return company ? (
              <Pressable
                key={`${party.name}-${party.role}`}
                accessibilityRole="button"
                onPress={() => router.push(`/company/${company.cik}`)}>
                <Chip label={label} color="accent" />
              </Pressable>
            ) : (
              <Chip key={`${party.name}-${party.role}`} label={label} outlined />
            );
          })}
        </Chips>
      ) : null}
    </View>
  );
}

/** One row per Reported figure. */
export function figureRows(figures: ReportedFigure[]) {
  return figures.map((figure) => (
    <Row
      key={`${figure.accession}-${figure.item}-${figure.period}-${figure.period_end}`}
      label={figureName(figure.item)}
      detail={figurePeriod(figure)}
      value={formatFigure(figure.value_text, figure.scale, figure.currency)}
    />
  ));
}

/** One row per guided item, or its withdrawal. */
export function guidanceRows(guidance: Guidance[]) {
  return guidance.map((item) => (
    <Row
      key={`${item.accession}-${item.item}-${item.label}-${item.horizon}`}
      label={item.item === 'other' ? item.label : figureName(item.item)}
      detail={
        item.item === 'other' || item.label.toLowerCase() === figureName(item.item).toLowerCase()
          ? item.horizon
          : `${item.label} · ${item.horizon}`
      }
      value={formatGuidance(item)}
    />
  ));
}

function capitalized(text: string): string {
  return text.charAt(0).toUpperCase() + text.slice(1);
}

const styles = StyleSheet.create({
  balance: { padding: Spacing.three, gap: Spacing.three },
  statement: { padding: Spacing.three, gap: Spacing.two + Spacing.half },
});
