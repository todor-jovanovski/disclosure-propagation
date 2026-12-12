import { companySymbol, displayName, type components } from '@disprop/shared';
import { Stack, router } from 'expo-router';
import { useState } from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';

import { useCompanySearch, useHoldings, usePortfolio, useSaveHoldings } from '@/api/hooks';
import { Field } from '@/components/form';
import { Monogram } from '@/components/monogram';
import { QueryState } from '@/components/query-state';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { ThemedText } from '@/components/themed-text';
import { Spacing } from '@/constants/theme';
import { draftOf, hold, remove, setShares, toHoldings, watch, type Draft } from '@/holdings/draft';
import { useTheme } from '@/hooks/use-theme';

type Company = components['schemas']['Company'];

const SEARCH_RESULTS = 8;

export default function HoldingsScreen() {
  const holdings = useHoldings();
  const portfolio = usePortfolio();
  const companies = new Map(
    (portfolio.data?.entries ?? []).map((entry) => [entry.company.cik, entry.company])
  );
  return (
    <QueryState query={holdings}>
      {(saved) => <Editor initial={draftOf(saved, companies)} />}
    </QueryState>
  );
}

function Editor({ initial }: { initial: Draft }) {
  const [draft, setDraft] = useState(initial);
  const [query, setQuery] = useState('');
  const search = useCompanySearch(query);
  const save = useSaveHoldings();
  const result = toHoldings(draft);
  const invalid = 'invalid' in result ? result.invalid : [];

  return (
    <Screen>
      <Stack.Screen
        options={{
          headerRight: () => (
            <Pressable
              accessibilityRole="button"
              disabled={invalid.length > 0 || save.isPending}
              onPress={() => {
                if ('invalid' in result) return;
                save.mutate(result, { onSuccess: () => router.back() });
              }}>
              <ThemedText type="link" themeColor={invalid.length ? 'textSecondary' : 'accent'}>
                Save
              </ThemedText>
            </Pressable>
          ),
        }}
      />
      <Section title="Add a company">
        <Field label="Ticker or name" value={query} onChangeText={setQuery} placeholder="NVDA" />
        {(search.data ?? []).slice(0, SEARCH_RESULTS).map((company) => (
          <Choice
            key={company.cik}
            company={company}
            actions={[
              ['Hold', () => setDraft(hold(draft, company))],
              ['Watch', () => setDraft(watch(draft, company))],
            ]}
          />
        ))}
      </Section>
      <Section
        title="Holdings"
        note={
          save.error?.message ??
          (invalid.length
            ? `Enter a share count for ${invalid.map((company) => company.symbol).join(', ')}.`
            : 'Share counts as held; the portfolio is valued at the latest close.')
        }>
        {draft.holdings.map(({ company, shares }) => (
          <Choice
            key={company.cik}
            company={company}
            shares={shares}
            onShares={(text) => setDraft(setShares(draft, company.cik, text))}
            actions={[['Remove', () => setDraft(remove(draft, company.cik))]]}
          />
        ))}
      </Section>
      <Section title="Watchlist">
        {draft.watchlist.map((company) => (
          <Choice
            key={company.cik}
            company={company}
            actions={[
              ['Hold', () => setDraft(hold(draft, company))],
              ['Remove', () => setDraft(remove(draft, company.cik))],
            ]}
          />
        ))}
      </Section>
    </Screen>
  );
}

function Choice({
  company,
  shares,
  onShares,
  actions,
}: {
  company: Company;
  shares?: string;
  onShares?: (text: string) => void;
  actions: [string, () => void][];
}) {
  const theme = useTheme();
  return (
    <View style={styles.choice}>
      <Monogram company={company} size={32} />
      <View style={styles.name}>
        <ThemedText type="strong">{companySymbol(company)}</ThemedText>
        <ThemedText type="small" themeColor="textSecondary" numberOfLines={1}>
          {displayName(company)}
        </ThemedText>
      </View>
      {onShares ? (
        <TextInput
          accessibilityLabel={`Shares of ${company.symbol}`}
          value={shares}
          onChangeText={onShares}
          keyboardType="decimal-pad"
          placeholder="Shares"
          placeholderTextColor={theme.textSecondary}
          style={[styles.shares, { color: theme.text, borderColor: theme.separator }]}
        />
      ) : null}
      {actions.map(([title, onPress]) => (
        <Pressable key={title} accessibilityRole="button" onPress={onPress} hitSlop={8}>
          <ThemedText type="link">{title}</ThemedText>
        </Pressable>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  choice: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: Spacing.two + Spacing.one,
    paddingHorizontal: Spacing.three,
    paddingVertical: Spacing.two,
    minHeight: 48,
  },
  name: { flex: 1 },
  shares: {
    width: 90,
    borderWidth: StyleSheet.hairlineWidth,
    borderRadius: 8,
    paddingHorizontal: Spacing.two,
    paddingVertical: Spacing.one,
    textAlign: 'right',
  },
});
