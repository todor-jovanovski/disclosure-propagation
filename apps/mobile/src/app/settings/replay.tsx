import { formatMoment } from '@disprop/shared';
import { useState } from 'react';

import { Answer } from '@/components/answer';
import { ActionButton, Field } from '@/components/form';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { momentText, parseMoment } from '@/settings/moment';
import { useSettings } from '@/settings/settings';

/** Where the app goes back to a past moment, standing still or with its clock running. */
export default function ReplayScreen() {
  const { asOf, replay, setReplay } = useSettings();
  const [moment, setMoment] = useState(replay ? momentText(replay.moment) : '');
  const parsed = parseMoment(moment);
  return (
    <Screen>
      <Answer detail="Every screen then shows only what was known at that moment: its prices, filings, links and forecasts.">
        {asOf ? `You are seeing ${formatMoment(asOf)}.` : 'Go back to any past moment.'}
      </Answer>
      <Section note="In your local time. With the clock running, updates arrive as they did then.">
        <Field
          label="Moment"
          value={moment}
          onChangeText={setMoment}
          placeholder="2022-05-25 22:15"
          keyboardType="numbers-and-punctuation"
        />
        <ActionButton
          title="Go to this moment"
          disabled={parsed === null}
          onPress={() => setReplay(parsed)}
        />
        <ActionButton
          title="Run the clock from this moment"
          disabled={parsed === null}
          onPress={() => setReplay(parsed, true)}
        />
        {asOf ? (
          <ActionButton primary title="Back to the present" onPress={() => setReplay(null)} />
        ) : null}
      </Section>
    </Screen>
  );
}
