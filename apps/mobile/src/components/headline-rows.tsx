import { formatMoment, type components } from '@disprop/shared';
import { Linking } from 'react-native';

import { Row } from '@/components/row';

export type Headline = components['schemas']['Headline'];

/** One row per news headline, opening the article when it has an address. */
export function headlineRows(headlines: Headline[]) {
  return headlines.map((headline) => {
    const url = headline.url;
    return (
      <Row
        key={`${headline.published_at}-${headline.headline}`}
        label={headline.headline}
        detail={[formatMoment(headline.published_at), headline.source].filter(Boolean).join(' · ')}
        onPress={url ? () => void Linking.openURL(url) : undefined}
      />
    );
  });
}

/** What every list of headlines says of them: shown for context, read by no model. */
export const HEADLINES_NOTE =
  'News from Alpaca (fiscal.ai), shown for context only: no forecast or Link reads it. ' +
  'The news begins on 29 April 2026.';
