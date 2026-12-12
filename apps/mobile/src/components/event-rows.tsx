import {
  MATERIAL_KIND_NAMES,
  companySymbol,
  eventName,
  formatDate,
  type Event,
} from '@disprop/shared';
import { router } from 'expo-router';

import { Chip, Chips } from '@/components/chip';
import { DateTile } from '@/components/date-tile';
import { Monogram } from '@/components/monogram';
import { Row } from '@/components/row';

/** One row per Event, opening its detail: led by its company's monogram, or with `showCompany`
 * false, by its Day 0. */
export function eventRows(events: Event[], showCompany = true) {
  return events.map((event) => (
    <Row
      key={event.event_id}
      leading={
        showCompany ? (
          <Monogram company={event.company} />
        ) : (
          <DateTile date={event.day0} tone={event.event_class} />
        )
      }
      label={
        showCompany
          ? `${companySymbol(event.company)} · ${eventName({ ...event, material_kinds: [] })}`
          : eventName({ ...event, material_kinds: [] })
      }
      detail={`Day 0 ${formatDate(event.day0)}`}
      accessory={
        event.material_kinds.length ? (
          <Chips>
            {event.material_kinds.map((kind) => (
              <Chip key={kind} label={MATERIAL_KIND_NAMES[kind] ?? kind} color="material" />
            ))}
          </Chips>
        ) : undefined
      }
      onPress={() => router.push(`/event/${event.event_id}`)}
    />
  ));
}
