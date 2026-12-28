import { createApiClient, type ApiClient, type components } from '@disprop/shared';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { useMemo } from 'react';

import { useSettings } from '@/settings/settings';
import { refreshWidget } from '@/updates/run';

export type Holdings = components['schemas']['Holdings'];

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string
  ) {
    super(message);
  }
}

/** The data of an openapi-fetch result, or an ApiError with the API's own explanation. */
async function unwrap<T>(
  result: Promise<{ data?: T; error?: unknown; response: Response }>
): Promise<T> {
  const { data, error, response } = await result;
  if (data !== undefined) return data;
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  const message = typeof detail === 'string' ? detail : `The API answered ${response.status}`;
  throw new ApiError(response.status, message);
}

/** The API client for the saved connection, or null before one is set. */
export function useApi(): { client: ApiClient | null; asOf: string | undefined } {
  const { connection, asOf } = useSettings();
  const client = useMemo(() => (connection ? createApiClient(connection) : null), [connection]);
  return { client, asOf: asOf ?? undefined };
}

function useAsOfQuery<T>(key: unknown[], fetch: (client: ApiClient, asOf?: string) => Promise<T>) {
  const { client, asOf } = useApi();
  return useQuery({
    queryKey: [...key, asOf ?? 'live'],
    queryFn: () => fetch(client!, asOf),
    enabled: client !== null,
  });
}

export function useStatus() {
  return useAsOfQuery(['status'], (client) => unwrap(client.GET('/v1/status')));
}

export function usePortfolio() {
  return useAsOfQuery(['portfolio'], (client, as_of) =>
    unwrap(client.GET('/v1/portfolio', { params: { query: { as_of } } }))
  );
}

/** What today's holdings were worth over the latest `sessions` closes. */
export function usePortfolioHistory(sessions: number) {
  return useAsOfQuery(['portfolio', 'history', sessions], (client, as_of) =>
    unwrap(client.GET('/v1/portfolio/history', { params: { query: { as_of, sessions } } }))
  );
}

export function useCalendar() {
  return useAsOfQuery(['calendar'], (client, as_of) =>
    unwrap(client.GET('/v1/calendar', { params: { query: { as_of } } }))
  );
}

export function useCompany(cik: number) {
  return useAsOfQuery(['company', cik], (client, as_of) =>
    unwrap(client.GET('/v1/companies/{cik}', { params: { path: { cik }, query: { as_of } } }))
  );
}

/** A company's adjusted closes over the latest `sessions` closes. */
export function usePriceHistory(cik: number, sessions: number) {
  return useAsOfQuery(['company', cik, 'prices', sessions], (client, as_of) =>
    unwrap(
      client.GET('/v1/companies/{cik}/prices', {
        params: { path: { cik }, query: { as_of, sessions } },
      })
    )
  );
}

export function useExposure() {
  return useAsOfQuery(['exposure'], (client, as_of) =>
    unwrap(client.GET('/v1/exposure', { params: { query: { as_of } } }))
  );
}

export function useTrackRecord() {
  return useAsOfQuery(['track-record'], (client, as_of) =>
    unwrap(client.GET('/v1/track-record', { params: { query: { as_of } } }))
  );
}

export function useEvent(eventId: string) {
  return useAsOfQuery(['event', eventId], (client, as_of) =>
    unwrap(
      client.GET('/v1/events/{event_id}', {
        params: { path: { event_id: eventId }, query: { as_of } },
      })
    )
  );
}

export function useEvents() {
  return useAsOfQuery(['events'], (client, as_of) =>
    unwrap(client.GET('/v1/events', { params: { query: { as_of } } }))
  );
}

export function useCompanySearch(query: string) {
  const { client, asOf } = useApi();
  const trimmed = query.trim();
  return useQuery({
    queryKey: ['search', trimmed, asOf ?? 'live'],
    queryFn: () =>
      unwrap(client!.GET('/v1/companies', { params: { query: { query: trimmed, as_of: asOf } } })),
    enabled: client !== null && trimmed.length > 0,
  });
}

export function useHoldings() {
  const { client } = useApi();
  return useQuery({
    queryKey: ['holdings'],
    queryFn: () => unwrap(client!.GET('/v1/holdings')),
    enabled: client !== null,
  });
}

/** Replaces the holdings and refreshes everything that depends on them. */
export function useSaveHoldings() {
  const { client, asOf } = useApi();
  const queries = useQueryClient();
  return useMutation({
    mutationFn: (holdings: Holdings) => unwrap(client!.PUT('/v1/holdings', { body: holdings })),
    onSuccess: (saved) => {
      queries.setQueryData(['holdings'], saved);
      for (const key of ['portfolio', 'calendar', 'events', 'exposure', 'updates']) {
        void queries.invalidateQueries({ queryKey: [key] });
      }
      void refreshWidget(client!, asOf, new Date()).catch(() => undefined);
    },
  });
}
