import {
  ROLE_NAMES,
  companySymbol,
  shortName,
  formatDate,
  linkStrength,
  type Link,
  type LinkRole,
} from '@disprop/shared';
import { router } from 'expo-router';
import { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { Chip, Chips } from '@/components/chip';
import { Monogram, NameMark } from '@/components/monogram';
import type { GraphNode } from '@/components/network-graph';
import { Quote } from '@/components/quote';
import { Row } from '@/components/row';
import { ThemedText } from '@/components/themed-text';
import { Spacing, type ThemeColor } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

export const ROLES: LinkRole[] = ['customer', 'supplier', 'competitor'];
export const ROLE_COLORS: Record<LinkRole, ThemeColor> = {
  customer: 'customer',
  supplier: 'supplier',
  competitor: 'competitor',
};
// The graph shows the most depended-on Links; the rows list them all.
const GRAPH_NODES = 8;

/** A Link's other firm: its ticker, or the name of an External entity or of a company that has not
 * traded by the moment. */
export function linkName(link: Link): string {
  return link.company?.symbol ?? (link.company ? shortName(link.company) : link.name);
}

/** Identifies a Link among a firm's: a pair of firms can be linked in more than one role. */
export function linkKey(link: Link): string {
  return `${link.role}-${link.company ? link.company.cik : link.name}`;
}

/** A Link as a row: the other firm, what it is to this one and how much, which opens the reports
 * that state it, each quote opening its filing. */
export function LinkRow({ link }: { link: Link }) {
  const [open, setOpen] = useState(false);
  const disclosers = new Set(link.evidence.map((report) => report.discloser.cik));
  return (
    <View>
      <Row
        leading={link.company ? <Monogram company={link.company} /> : <NameMark name={link.name} />}
        label={linkName(link)}
        detail={
          link.company?.symbol
            ? `${shortName(link.company)}, ${uncapitalized(linkStrength(link))}`
            : linkStrength(link)
        }
        accessory={
          <Chips>
            <Chip label={ROLE_NAMES[link.role].one} color={ROLE_COLORS[link.role]} />
            {disclosers.size > 1 ? <Chip label="Both disclose it" /> : null}
            {link.company ? null : <Chip label="Not listed" outlined />}
          </Chips>
        }
        value={String(link.evidence.length)}
        valueDetail={link.evidence.length === 1 ? 'report' : 'reports'}
        accessibilityLabel={`${linkName(link)}, ${ROLE_NAMES[link.role].one}, ${
          open ? 'hide' : 'show'
        } the filings that state it`}
        onPress={() => setOpen(!open)}
      />
      {open ? <LinkEvidence link={link} /> : null}
    </View>
  );
}

function uncapitalized(text: string): string {
  return text.charAt(0).toLowerCase() + text.slice(1);
}

function LinkEvidence({ link }: { link: Link }) {
  return (
    <View style={styles.evidence}>
      <ThemedText type="caption" themeColor="textSecondary">
        Linked since {formatDate(link.since.slice(0, 10))}, as these annual reports state it
      </ThemedText>
      {link.evidence.flatMap((report) =>
        report.quotes.map((quote, index) => (
          <Quote
            key={`${report.accession}-${index}`}
            text={quote}
            source={`${companySymbol(report.discloser)}’s annual report, ${formatDate(
              report.accepted_at.slice(0, 10)
            )}`}
            url={report.url}
            color={ROLE_COLORS[link.role]}
          />
        ))
      )}
      {link.company ? <OpenCompany cik={link.company.cik} symbol={linkName(link)} /> : null}
    </View>
  );
}

function OpenCompany({ cik, symbol }: { cik: number; symbol: string }) {
  return (
    <Pressable
      accessibilityRole="button"
      hitSlop={6}
      onPress={() => router.push(`/company/${cik}`)}>
      <ThemedText type="smallStrong" themeColor="accent">
        Open {symbol}
      </ThemedText>
    </Pressable>
  );
}

/** The most depended-on Links as a graph's nodes in their role's color, and the legend of the
 * roles they show. */
export function useLinkGraph(links: Link[]): {
  nodes: GraphNode[];
  legend: { label: string; color: string }[];
} {
  const theme = useTheme();
  const shown = [...links].sort((a, b) => b.weight - a.weight).slice(0, GRAPH_NODES);
  const roles = new Set(shown.map((link) => link.role));
  return {
    nodes: shown.map((link) => ({
      key: linkKey(link),
      company: link.company,
      name: link.company ? linkName(link) : link.name,
      strength: link.weight,
      caption: link.revenue_share !== null ? `${Math.round(link.revenue_share * 100)}%` : undefined,
      color: theme[ROLE_COLORS[link.role]],
    })),
    legend: ROLES.filter((role) => roles.has(role)).map((role) => ({
      label: ROLE_NAMES[role].one,
      color: theme[ROLE_COLORS[role]],
    })),
  };
}

const styles = StyleSheet.create({
  evidence: {
    gap: Spacing.three,
    paddingHorizontal: Spacing.three,
    paddingBottom: Spacing.three,
  },
});
