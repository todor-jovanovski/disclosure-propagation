import {
  findRange,
  formatMoneyRange,
  formatRange,
  horizonName,
  rangeName,
  type Range,
} from '@disprop/shared';

import { Row } from '@/components/row';

const SHOWN = [
  [1, 0.8],
  [1, 0.95],
  [5, 0.8],
  [5, 0.95],
] as const;

/** One row per range, for a Section: its name and horizon, the range of returns, and of the
 * value if given. */
export function rangeRows(ranges: Range[], value?: number | null, horizons: number[] = [1, 5]) {
  return SHOWN.filter(([horizon]) => horizons.includes(horizon)).map(([horizon, coverage]) => {
    const range = findRange(ranges, horizon, coverage);
    if (!range) return null;
    return (
      <Row
        key={`${horizon}-${coverage}`}
        label={rangeName(range)}
        detail={horizonName(horizon)}
        value={formatRange(range)}
        valueDetail={value ? formatMoneyRange(range, value) : undefined}
      />
    );
  });
}
