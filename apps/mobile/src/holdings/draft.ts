import type { components } from '@disprop/shared';

type Company = components['schemas']['Company'];
type Holdings = components['schemas']['Holdings'];

/** Holdings being edited: share counts as typed, and the watched companies. */
export type Draft = {
  holdings: { company: Company; shares: string }[];
  watchlist: Company[];
};

export function draftOf(holdings: Holdings, companies: Map<number, Company>): Draft {
  const company = (cik: number) => companies.get(cik) ?? { cik, symbol: null, name: null };
  return {
    holdings: holdings.holdings.map((position) => ({
      company: company(position.cik),
      shares: String(position.shares),
    })),
    watchlist: holdings.watchlist.map(company),
  };
}

/** The draft without the company, wherever it was. */
export function remove(draft: Draft, cik: number): Draft {
  return {
    holdings: draft.holdings.filter((holding) => holding.company.cik !== cik),
    watchlist: draft.watchlist.filter((company) => company.cik !== cik),
  };
}

/** Holds the company, moving it off the watchlist; a held one keeps its shares. */
export function hold(draft: Draft, company: Company): Draft {
  if (draft.holdings.some((holding) => holding.company.cik === company.cik)) return draft;
  const rest = remove(draft, company.cik);
  return { ...rest, holdings: [...rest.holdings, { company, shares: '' }] };
}

/** Watches the company, moving it out of the holdings. */
export function watch(draft: Draft, company: Company): Draft {
  const rest = remove(draft, company.cik);
  return { ...rest, watchlist: [...rest.watchlist, company] };
}

export function setShares(draft: Draft, cik: number, shares: string): Draft {
  return {
    ...draft,
    holdings: draft.holdings.map((holding) =>
      holding.company.cik === cik ? { ...holding, shares } : holding
    ),
  };
}

/** The holdings to save, or the companies whose share counts are not positive numbers. */
export function toHoldings(draft: Draft): Holdings | { invalid: Company[] } {
  const parsed = draft.holdings.map((holding) => ({
    company: holding.company,
    shares: Number(holding.shares.replace(',', '.')),
  }));
  const invalid = parsed.filter(({ shares }) => !Number.isFinite(shares) || shares <= 0);
  if (invalid.length) return { invalid: invalid.map(({ company }) => company) };
  return {
    holdings: parsed.map(({ company, shares }) => ({ cik: company.cik, shares })),
    watchlist: draft.watchlist.map((company) => company.cik),
  };
}
