// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Briefcase, type BriefcaseView } from '../api/client';
import BriefcasePanel from './BriefcasePanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const held: Briefcase = {
  id: 'b1', status: 'held', holder_id: 'w1', holder_name: 'Ada Stone', championship_id: 'c1',
  championship_name: 'Grand Title', champion_id: 'w2', champion_name: 'Bo Reyes', won_on: '2026-03-01',
  expires_on: '2027-03-01', days_left: 200, cash_in_show_id: null, outcome: null, closed_on: null,
};

const view = (over: Partial<BriefcaseView> = {}): BriefcaseView => ({
  briefcase: held, can_contest: false, contest_blocked_by: 'already out', history: [],
  cash_in_shows: [{ show_id: 's1', show_name: 'Monday Brawl', game_date: '2026-09-07', is_live: true }],
  ...over,
});

it('shows the holder and cashes in on a live show', async () => {
  vi.spyOn(api, 'getBriefcase').mockResolvedValue(view());
  const cash = vi.spyOn(api, 'cashInBriefcase').mockResolvedValue(
    view({ briefcase: { ...held, status: 'pending', cash_in_show_id: 's1' }, cash_in_shows: [] }));
  renderWithQuery(<BriefcasePanel federationId="f" />);

  expect((await screen.findByTestId('briefcase-holder')).textContent)
    .toContain('Ada Stone holds the briefcase for the Grand Title (champion: Bo Reyes), with 200 days left.');
  fireEvent.click(screen.getByRole('button', { name: 'Cash in next' }));
  await waitFor(() => expect(cash).toHaveBeenCalledWith('f', 's1'));
  expect(await screen.findByText(/The cash-in is on the card/)).toBeDefined();
});

it('explains how to put a briefcase on the line and lists past ones', async () => {
  vi.spyOn(api, 'getBriefcase').mockResolvedValue(view({
    briefcase: null, can_contest: true, contest_blocked_by: null, cash_in_shows: [],
    history: [{ ...held, status: 'cashed', outcome: 'won' }],
  }));
  renderWithQuery(<BriefcasePanel federationId="f" />);
  expect(await screen.findByText(/Book a ladder match with the briefcase on the line/)).toBeDefined();
  expect(screen.getByText('Ada Stone won it on 2026-03-01 and cashed in and won.')).toBeDefined();
});
