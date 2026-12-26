// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type RevoiceView } from '../api/client';
import RevoicePanel from './RevoicePanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const row = (id: string, state: 'ready' | 'written') => ({ match_id: id, title: `${id} match`, state });
const two: RevoiceView = { matches: [row('a', 'ready'), row('b', 'ready')], ready: 2, blocked: null, price_usd: 0.012 };

it('calls the matches one by one and says what it costs first', async () => {
  vi.spyOn(api, 'getRevoice').mockResolvedValue(two);
  const call = vi.spyOn(api, 'revoiceMatch')
    .mockResolvedValueOnce({ ...two, matches: [row('a', 'written'), row('b', 'ready')], ready: 1 })
    .mockResolvedValueOnce({ ...two, matches: [row('a', 'written'), row('b', 'written')], ready: 0 });
  const changed = vi.fn();
  const { container } = render(<RevoicePanel showId="s" onChanged={changed} />);
  expect(await screen.findByText(/costs about \$0\.01/)).toBeDefined();
  expect(call).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Re-voice the show' }));
  await waitFor(() => expect(container.textContent).toBe(''));
  expect(call.mock.calls).toEqual([['s', 'a'], ['s', 'b']]);
  expect(changed).toHaveBeenCalledTimes(2);
});

it('offers no button when the budget is spent', async () => {
  vi.spyOn(api, 'getRevoice').mockResolvedValue({ ...two, blocked: "Today's AI budget is spent. Try again tomorrow." });
  render(<RevoicePanel showId="s" onChanged={() => {}} />);
  expect(await screen.findByText(/budget is spent/)).toBeDefined();
  expect(screen.queryByRole('button')).toBeNull();
});
