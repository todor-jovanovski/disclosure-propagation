import { useState } from 'react';

import { DeliverySettings } from '@/ambient/delivery-settings';
import { Answer } from '@/components/answer';
import { ActionButton } from '@/components/form';
import { Screen } from '@/components/screen';
import { Section } from '@/components/section';
import { useSettings } from '@/settings/settings';
import { readPushSetup, type PushSetup } from '@/updates/push';
import { runUpdateCheck } from '@/updates/run';

// What the latest registration for the live pipeline's pushes means for when updates arrive.
const PUSH_NOTES: Record<PushSetup, string> = {
  registered: 'Your server wakes the app when filings arrive.',
  'no project':
    'Pushes from your server need the app built with an Expo project; until then the app checks ' +
    'when the system lets it.',
  'not connected': 'The app checks for updates once it is connected.',
  failed: 'Registering for pushes failed, so the app checks when the system lets it.',
};

/** When and how updates reach the user, and what the phone may sense to decide it. */
export default function DeliveryScreen() {
  const { connection } = useSettings();
  const [checked, setChecked] = useState<string | null>(null);
  return (
    <Screen>
      <Answer detail="An update is a release at a company you hold or watch, or at one linked to a holding.">
        Updates should reach you when they matter and you can look.
      </Answer>
      <DeliverySettings />
      <Section
        title="Checking for updates"
        note={checked ?? PUSH_NOTES[readPushSetup() ?? 'not connected']}>
        <ActionButton
          title="Check now"
          disabled={!connection}
          onPress={() =>
            void runUpdateCheck('manual')
              .then((decisions) =>
                setChecked(
                  decisions.length
                    ? `${decisions.length} new since the last check.`
                    : 'Nothing new since the last check.'
                )
              )
              .catch((error: Error) => setChecked(error.message))
          }
        />
      </Section>
    </Screen>
  );
}
