import { displayName, type Company } from '@disprop/shared';
import { StyleSheet, Text, View, useColorScheme } from 'react-native';

import { MarkHues } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** The hue that stands for a company wherever it appears: its mark, its share of the portfolio. */
export function useCompanyHue(): (company: Pick<Company, 'cik'>) => string {
  const scheme = useColorScheme() === 'dark' ? 'dark' : 'light';
  return ({ cik }) => {
    // Knuth's multiplicative hash spreads nearby CIKs over the hues.
    const hash = Math.imul(cik, 2654435761) >>> 0;
    return MarkHues[hash % MarkHues.length][scheme];
  };
}

/** A company's ticker in its hue on a tint of it, as a mark that lists and graphs share; a company
 * that has not traded by the moment has no ticker, and gets its name's initials. */
export function Monogram({ company, size = 40 }: { company: Company; size?: number }) {
  const hueOf = useCompanyHue();
  const theme = useTheme();
  if (!company.symbol) return <NameMark name={displayName(company)} size={size} />;
  const text = company.symbol.slice(0, 5);
  const scale = text.length <= 2 ? 0.36 : text.length === 3 ? 0.3 : text.length === 4 ? 0.25 : 0.21;
  const hue = hueOf(company);
  return (
    <View
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      style={[
        styles.mark,
        // Opaque under the tint, so a graph's lines do not show through it.
        {
          width: size,
          height: size,
          borderRadius: size / 2,
          backgroundColor: theme.backgroundElement,
        },
      ]}>
      <View
        style={[StyleSheet.absoluteFill, { borderRadius: size / 2, backgroundColor: `${hue}26` }]}
      />
      <Text
        numberOfLines={1}
        maxFontSizeMultiplier={1}
        style={[styles.text, { color: hue, fontSize: size * scale }]}>
        {text}
      </Text>
    </View>
  );
}

/** An External entity's mark: its name's initials, outlined rather than filled, since it has no
 * listing to open. */
export function NameMark({ name, size = 40 }: { name: string; size?: number }) {
  const theme = useTheme();
  const initials = name
    .split(/\s+/)
    .filter((word) => /^[\p{L}\p{N}]/u.test(word))
    .slice(0, 2)
    .map((word) => word[0].toUpperCase())
    .join('');
  return (
    <View
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      style={[
        styles.mark,
        {
          width: size,
          height: size,
          borderRadius: size / 2,
          borderWidth: 1.5,
          borderColor: theme.textTertiary,
          backgroundColor: theme.backgroundElement,
        },
      ]}>
      <Text
        numberOfLines={1}
        maxFontSizeMultiplier={1}
        style={[styles.text, { color: theme.textSecondary, fontSize: size * 0.34 }]}>
        {initials || '?'}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  mark: { alignItems: 'center', justifyContent: 'center' },
  text: { fontWeight: 700, letterSpacing: -0.2 },
});
