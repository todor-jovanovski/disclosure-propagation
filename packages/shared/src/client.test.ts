import assert from 'node:assert/strict';
import { test } from 'node:test';

import { createApiClient } from './client.ts';

test('requests go to the API with the device token', async () => {
  const requests: Request[] = [];
  const fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    requests.push(new Request(input, init));
    return Response.json({ api_version: '1' });
  };
  const client = createApiClient({ baseUrl: 'http://api.test', token: 'secret', fetch });

  const { data } = await client.GET('/v1/status');

  assert.deepEqual(data, { api_version: '1' });
  assert.equal(requests[0]?.url, 'http://api.test/v1/status');
  assert.equal(requests[0]?.headers.get('Authorization'), 'Bearer secret');
});
