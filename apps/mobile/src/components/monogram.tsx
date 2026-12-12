import type { Company } from '@disprop/shared';
import { StyleSheet, Text, View } from 'react-native';

import { MonogramHues } from '@/constants/theme';

/** The hue that stands for a company wherever it appears: its monogram, its share of the
 * portfolio, its node in a graph. */
export function companyHue(company: Pick<Company, 'cik'>): string {
  // Knuth's multiplicative hash spreads nearby CIKs over the hues.
  const hash = Math.imul(company.cik, 2654435761) >>> 0;
  return MonogramHues[hash % MonogramHues.length];
}

/** A company's ticker on its hue, as a mark that lists and graphs share. */
export function Monogram({ company, size = 36 }: { company: Company; size?: number }) {
  const text = (company.symbol ?? '?').slice(0, 5);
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

const styles = StyleSheet.create({
  mark: { alignItems: 'center', justifyContent: 'center' },
  text: { color: '#FFFFFF', fontWeight: 700, letterSpacing: -0.2 },
});
