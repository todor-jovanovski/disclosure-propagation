import createClient from 'openapi-fetch';

import type { paths } from './schema.ts';

export type ApiClientOptions = {
  /** The API's origin, such as `http://127.0.0.1:8000`. */
  baseUrl: string;
  /** The device token (ADR-0021). */
  token: string;
  fetch?: typeof globalThis.fetch;
};

/** A typed client for the thesis API, sending the device token with every request. */
export function createApiClient({ baseUrl, token, fetch }: ApiClientOptions) {
  const client = createClient<paths>({ baseUrl, fetch });
  client.use({
    onRequest({ request }) {
      request.headers.set('Authorization', `Bearer ${token}`);
      return request;
    },
  });
  return client;
}

export type ApiClient = ReturnType<typeof createApiClient>;
