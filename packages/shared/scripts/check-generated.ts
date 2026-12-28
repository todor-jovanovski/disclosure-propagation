// Fails when the committed client types or schema hash differ from what `openapi.json` generates.
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { join } from 'node:path';

import { HASH_FILE, schemaHashModule } from './schema-hash.ts';

const directory = mkdtempSync(join(tmpdir(), 'disprop-schema-'));
try {
  const generated = join(directory, 'schema.ts');
  execFileSync('openapi-typescript', ['openapi.json', '--output', generated], { stdio: 'ignore' });
  if (readFileSync(generated, 'utf8') !== readFileSync('src/schema.ts', 'utf8')) {
    console.error('src/schema.ts is out of date: run `pnpm generate`.');
    process.exitCode = 1;
  }
  if (readFileSync(HASH_FILE, 'utf8') !== schemaHashModule()) {
    console.error(`${HASH_FILE} is out of date: run \`pnpm generate\`.`);
    process.exitCode = 1;
  }
} finally {
  rmSync(directory, { recursive: true });
}
