import { shortName, eventLabel, formatDate, type Event } from '@disprop/shared';
import { router } from 'expo-router';

import { DateTile } from '@/components/date-tile';
import { Monogram } from '@/components/monogram';
import { Row } from '@/components/row';

/** One row per Event, opening its detail: led by its company's mark, or with `showCompany` false,
 * by the day the market could first react, which leaves the row its year. */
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
      label={showCompany ? shortName(event.company) : eventLabel(event)}
      detail={
        showCompany ? `${eventLabel(event)}, ${formatDate(event.day0)}` : event.day0.slice(0, 4)
      }
      onPress={() => router.push(`/event/${event.event_id}`)}
    />
  ));
}
