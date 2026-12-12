import { companySymbol, displayName, type components } from '@disprop/shared';
import { router } from 'expo-router';

import { Monogram } from '@/components/monogram';
import { Row } from '@/components/row';

export type Partner = components['schemas']['Partner'];

/** One row per return-correlation partner, opening its company. */
export function partnerRows(partners: Partner[]) {
  return partners.map((partner) => (
    <Row
      key={partner.company.cik}
      leading={<Monogram company={partner.company} />}
      label={companySymbol(partner.company)}
      detail={displayName(partner.company)}
      value={partner.correlation.toFixed(2)}
      valueDetail="correlation"
      onPress={() => router.push(`/company/${partner.company.cik}`)}
    />
  ));
}
