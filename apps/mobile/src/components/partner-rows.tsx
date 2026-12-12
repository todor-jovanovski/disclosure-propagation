import { type components } from '@disprop/shared';
import { router } from 'expo-router';

import { Row } from '@/components/row';

type Partner = components['schemas']['Partner'];

/** One row per return-correlation partner, opening its company. */
export function partnerRows(partners: Partner[]) {
  return partners.map((partner) => (
    <Row
      key={partner.company.cik}
      label={partner.company.symbol ?? `CIK ${partner.company.cik}`}
      detail={partner.company.name ?? undefined}
      value={`${partner.correlation.toFixed(2)}`}
      valueDetail="correlation"
      onPress={() => router.push(`/company/${partner.company.cik}`)}
    />
  ));
}
