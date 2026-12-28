import * as BackgroundTask from 'expo-background-task';
import * as TaskManager from 'expo-task-manager';

import { runUpdateCheck } from '@/updates/run';

const TASK = 'disprop-updates';
// The operating system decides when the task runs; this is only the shortest wait it allows.
const MINUTES = 15;

TaskManager.defineTask(TASK, async () => {
  try {
    await runUpdateCheck('background');
    return BackgroundTask.BackgroundTaskResult.Success;
  } catch {
    return BackgroundTask.BackgroundTaskResult.Failed;
  }
});

/** Checks for updates in the background too, as often as the system lets the app. */
export async function checkInBackground(): Promise<void> {
  // A simulator has no background tasks.
  const status = await BackgroundTask.getStatusAsync();
  if (status === BackgroundTask.BackgroundTaskStatus.Restricted) return;
  if (!(await TaskManager.isTaskRegisteredAsync(TASK))) {
    await BackgroundTask.registerTaskAsync(TASK, { minimumInterval: MINUTES });
  }
}
