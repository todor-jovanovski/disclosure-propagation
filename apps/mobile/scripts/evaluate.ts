// Evaluates delivery policies offline on an exported decision log (Settings, Decision log):
//   pnpm --filter @disprop/mobile evaluate <log.jsonl> [--replay]
// The log's earlier half trains the learned policy and the reward model, and every policy is
// evaluated on the later half, so that no policy is scored on the decisions it learned from.
import { readFileSync } from 'node:fs';

import type { Decision, Response } from '../src/ambient/decisions.ts';
import {
  always,
  behavior,
  doublyRobust,
  interruptionsPerDay,
  ips,
  learned,
  rules,
  snips,
  train,
  type Target,
} from '../src/ambient/evaluation.ts';

const [path, ...flags] = process.argv.slice(2);
if (!path) {
  console.error('Usage: evaluate <log.jsonl> [--replay]');
  process.exit(2);
}
const replay = flags.includes('--replay');

const decisions: Decision[] = [];
const responses: Response[] = [];
for (const line of readFileSync(path, 'utf8').split('\n')) {
  if (!line.trim()) continue;
  const { type, ...record } = JSON.parse(line);
  if (type === 'decision') decisions.push(record as Decision);
  else if (type === 'response') responses.push(record as Response);
}
// Without the permission to notify no policy had a choice.
const muted = decisions.filter((decision) => decision.replay === replay && decision.muted);
const studied = decisions
  .filter((decision) => decision.replay === replay && !decision.muted)
  .sort((a, b) => a.decidedAt.localeCompare(b.decidedAt));
const half = Math.floor(studied.length / 2);
const [training, evaluation] = [studied.slice(0, half), studied.slice(half)];
const settled = evaluation.filter((decision) => decision.reward !== null);

const round = (value: number) => (Number.isFinite(value) ? value.toFixed(3) : 'n/a');
const logged = behavior(studied, responses);
console.log(
  `Decisions: ${studied.length} (${replay ? 'replay' : 'live'}), ${settled.length} settled in the evaluation half; ${muted.length} left out, made without the permission to notify\n`
);
console.log('| Behavior as logged | Value |\n|---|---|');
console.log(`| Response rate | ${round(logged.responseRate)} |`);
console.log(
  `| Median minutes to open | ${logged.minutesToOpen === null ? 'n/a' : round(logged.minutesToOpen)} |`
);
console.log(`| Urgent updates delayed | ${logged.urgentDelayed} |`);
console.log(`| Interruptions per day | ${round(logged.interruptionsPerDay)} |`);
console.log(
  `| Notified, Digest, widget | ${logged.byMode.notify}, ${logged.byMode.digest}, ${logged.byMode.widget} |`
);
console.log(
  `| Median minutes from filing to decision | ${logged.minutesToDecision === null ? 'n/a' : round(logged.minutesToDecision)} |`
);
const { push, background, foreground, clock, manual } = logged.byTrigger;
console.log(
  `| Decided after a push, a background check, opening the app, the clock, by hand | ${push}, ${background}, ${foreground}, ${clock}, ${manual} |\n`
);

const model = train(training);
const policies: [string, Target][] = [
  ['Always notify', always],
  ['Rules', rules],
  ['Learned', learned(training)],
];
console.log(
  '| Policy | IPS | SNIPS | Doubly robust | Interruptions per day |\n|---|---|---|---|---|'
);
for (const [name, target] of policies) {
  console.log(
    `| ${name} | ${round(ips(settled, target))} | ${round(snips(settled, target))} | ` +
      `${round(doublyRobust(settled, target, model))} | ${round(interruptionsPerDay(evaluation, target))} |`
  );
}
