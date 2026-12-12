import { eventName, formatDate, type Event } from '@disprop/shared';
import { router } from 'expo-router';

import { Row } from '@/components/row';

/** One row per Event, opening its detail. */
export function eventRows(events: Event[], showCompany = true) {
  return events.map((event) => (
    <Row
      key={event.event_id}
      label={
        showCompany
          ? `${event.company.symbol ?? event.company.name} · ${eventName(event)}`
          : eventName(event)
      }
      detail={`Day 0 ${formatDate(event.day0)}`}
      onPress={() => router.push(`/event/${event.event_id}`)}
    />
  ));
}
