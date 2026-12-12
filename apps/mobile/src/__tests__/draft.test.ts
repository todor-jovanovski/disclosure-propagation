import { draftOf, hold, remove, setShares, toHoldings, watch } from '@/holdings/draft';

const apple = { cik: 320193, symbol: 'AAPL', name: 'Apple Inc.' };
const nvidia = { cik: 1045810, symbol: 'NVDA', name: 'NVIDIA CORP' };

test('a saved portfolio becomes a draft with names where known', () => {
  const draft = draftOf(
    { holdings: [{ cik: apple.cik, shares: 10 }], watchlist: [nvidia.cik] },
    new Map([[apple.cik, apple]])
  );

  expect(draft.holdings).toEqual([{ company: apple, shares: '10' }]);
  expect(draft.watchlist).toEqual([{ cik: nvidia.cik, symbol: null, name: null }]);
});

test('holding a watched company moves it, and watching a held one moves it back', () => {
  let draft = watch({ holdings: [], watchlist: [] }, nvidia);
  draft = hold(draft, nvidia);
  expect(draft).toEqual({ holdings: [{ company: nvidia, shares: '' }], watchlist: [] });

  draft = watch(draft, nvidia);
  expect(draft).toEqual({ holdings: [], watchlist: [nvidia] });
  expect(remove(draft, nvidia.cik)).toEqual({ holdings: [], watchlist: [] });
});

test('holdings save only with positive share counts', () => {
  let draft = hold(hold({ holdings: [], watchlist: [] }, apple), nvidia);
  draft = setShares(draft, apple.cik, '12,5');

  expect(toHoldings(draft)).toEqual({ invalid: [nvidia] });
  expect(toHoldings(setShares(draft, nvidia.cik, '3'))).toEqual({
    holdings: [
      { cik: apple.cik, shares: 12.5 },
      { cik: nvidia.cik, shares: 3 },
    ],
    watchlist: [],
  });
});
