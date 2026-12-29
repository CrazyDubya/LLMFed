// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type SealedBids } from '../api/client';
import SealedBidsPanel from './SealedBidsPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const view: SealedBids = { on: true, star: 70, days: 7, weeks: { min: 13, max: 156, usual: 52 }, past: [],
  open: [{ wrestler_id: 'ana', name: 'Ana', night: '2026-03-09', popularity: 88, worth: 4000, yours: null }] };

it('seals a bid and can take it back', async () => {
  vi.spyOn(api, 'getSealedBids').mockResolvedValue(view);
  const bid = vi.spyOn(api, 'handInBid').mockResolvedValue({ ...view, open: [{ ...view.open[0], yours: { salary: 5000, weeks: 52 } }] });
  const back = vi.spyOn(api, 'takeBidBack').mockResolvedValue({ ...view, open: [],
    past: [{ wrestler_id: 'x', name: 'Bo', date: '2026-02-01', bids: 3, winner: 'Apex' }] });
  render(<SealedBidsPanel federationId="f" />);
  fireEvent.change(await screen.findByLabelText('Weekly pay for Ana'), { target: { value: '5000' } });
  fireEvent.click(screen.getByRole('button', { name: 'Seal the bid' }));
  expect(await screen.findByText(/Your bid is in: \$5,000 for 52 weeks/)).toBeDefined();
  expect(bid).toHaveBeenCalledWith('f', 'ana', 5000, 52);
  fireEvent.click(screen.getByRole('button', { name: 'Take it back' }));
  expect(await screen.findByText('2026-02-01: Bo to Apex, from 3 bids')).toBeDefined();
  expect(back).toHaveBeenCalledWith('f', 'ana');
});
