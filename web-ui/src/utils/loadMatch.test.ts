import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { loadMatch } from './loadMatch';

afterEach(() => vi.restoreAllMocks());

it('asks for a show once for all its matches, then again the next time', async () => {
  const show = vi.spyOn(api, 'getShowResults').mockResolvedValue([{ id: 'a' }, { id: 'b' }]);
  const one = vi.spyOn(api, 'getMatch').mockResolvedValue({ id: 'c' });
  expect(await Promise.all(['a', 'b', 'c'].map(id => loadMatch('s', id)))).toEqual([{ id: 'a' }, { id: 'b' }, { id: 'c' }]);
  expect(show).toHaveBeenCalledTimes(1);
  expect(one.mock.calls.map(call => call[0])).toEqual(['c']); // the one the show didn't bring
  await loadMatch('s', 'a');
  expect(show).toHaveBeenCalledTimes(2);
});

it('asks for each match by itself when the show cannot be read', async () => {
  vi.spyOn(api, 'getShowResults').mockRejectedValue(new Error('no'));
  vi.spyOn(api, 'getMatch').mockImplementation(async id => ({ id }));
  expect(await Promise.all(['a', 'b'].map(id => loadMatch('s', id)))).toEqual([{ id: 'a' }, { id: 'b' }]);
});
