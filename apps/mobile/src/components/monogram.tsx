import { displayName, type Company } from '@disprop/shared';
import { StyleSheet, Text, View } from 'react-native';

import { MonogramHues } from '@/constants/theme';
import { useTheme } from '@/hooks/use-theme';

/** The hue that stands for a company wherever it appears: its monogram, its share of the
 * portfolio, its node in a graph. */
export function companyHue(company: Pick<Company, 'cik'>): string {
  // Knuth's multiplicative hash spreads nearby CIKs over the hues.
  const hash = Math.imul(company.cik, 2654435761) >>> 0;
  return MonogramHues[hash % MonogramHues.length];
}

/** A company's ticker on its hue, as a mark that lists and graphs share; a company that has not
 * traded by the moment has no ticker, and gets its name's initials. */
export function Monogram({ company, size = 36 }: { company: Company; size?: number }) {
  if (!company.symbol) return <NameMark name={displayName(company)} size={size} />;
  const text = company.symbol.slice(0, 5);
  const scale = text.length <= 2 ? 0.4 : text.length === 3 ? 0.33 : text.length === 4 ? 0.27 : 0.22;
  return (
    <View
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
      style={[
        styles.mark,
        {
          width: size,
          height: size,
          borderRadius: size * 0.3,
          backgroundColor: companyHue(company),
        },
      ]}>
      <Text numberOfLines={1} style={[styles.text, { fontSize: size * scale }]}>
        {text}
      </Text>
    </View>
  );
}

/** An External entity's mark: its name's initials, outlined rather than filled, since it has no
 * listing to open. */
export function NameMark({ name, size = 36 }: { name: string; size?: number }) {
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
          borderRadius: size * 0.3,
          borderWidth: 1.5,
          borderColor: theme.textTertiary,
          backgroundColor: theme.backgroundElement,
        },
      ]}>
      <Text
        numberOfLines={1}
        style={[styles.text, { color: theme.textSecondary, fontSize: size * 0.36 }]}>
        {initials || '?'}
      </Text>
    </View>
  );
}

const styles = StyleSheet.create({
  mark: { alignItems: 'center', justifyContent: 'center' },
  text: { color: '#FFFFFF', fontWeight: 700, letterSpacing: -0.2 },
});
