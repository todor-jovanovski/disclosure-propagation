import type { Company } from '@disprop/shared';
import { StyleSheet, View } from 'react-native';

import { companyHue } from '@/components/monogram';
import { Radius, Spacing } from '@/constants/theme';

/** Each holding's share of the portfolio's value as a segment in its company's hue, largest
 * first, matching the monograms of the rows under it. */
export function AllocationBar({ shares }: { shares: { company: Company; weight: number }[] }) {
  const ordered = [...shares]
    .filter((share) => share.weight > 0)
    .sort((a, b) => b.weight - a.weight);
  if (!ordered.length) return null;
  return (
    <View style={styles.bar} accessible={false}>
      {ordered.map(({ company, weight }) => (
        <View
          key={company.cik}
          style={[styles.segment, { flex: weight, backgroundColor: companyHue(company) }]}
        />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  bar: {
    flexDirection: 'row',
    height: 10,
    gap: 2,
    borderRadius: Radius.pill,
    overflow: 'hidden',
    marginHorizontal: Spacing.three,
    marginVertical: Spacing.three,
  },
  segment: { height: '100%' },
});
