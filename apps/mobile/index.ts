// The background tasks are defined before anything else, since Android runs them in a headless
// start that renders no screen: a task defined only in modules a screen imports is missing there.
import '@/updates/background';
import '@/updates/push';
import 'expo-router/entry';
