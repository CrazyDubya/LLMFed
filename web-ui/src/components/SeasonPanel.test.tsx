// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type SeasonView } from '../api/client';
import SeasonPanel from './SeasonPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const base: SeasonView = {
  year: 2027, current_year: 2027, today: '2027-12-05',
  calendar: [
    { date: '2027-04-01', label: 'Hall of Fame induction', kind: 'season', past: true },
    { date: '2027-12-31', label: 'Year-end awards and the season recap', kind: 'season', past: false },
  ],
  awards: [{
    award_id: 'aw1', category: 'match', name: 'Match of the Year', status: 'nominated', voting_open: true,
    nominees: [{ id: 'm1', label: 'Ace vs Bolt', detail: '4.6 stars' }, { id: 'm2', label: 'Cole vs Dax', detail: '4.1 stars' }],
    winner_id: null, winner_label: null, tally: null, your_vote: null,
  }],
  challenges: {
    year: 2027, picks_left: 2,
    mine: [{ challenge_id: 'c1', key: 'ten_shows', title: 'Run 10 shows', detail: '', status: 'active',
      progress: 4, target: 10, picked_date: '2027-02-01', completed_date: null }],
    catalogue: [
      { key: 'ten_shows', title: 'Run 10 shows', detail: '', taken: true },
      { key: 'sellout', title: 'Sell out a show', detail: '', taken: false },
    ],
  },
  trophies: [{ year: 2026, title: 'Run a 4-star show', date: '2026-05-01' }],
  hall_of_fame: [{ name: 'Old Timer', date: '2027-04-01', legacy_score: 300 }],
  past_years: [{ year: 2026, shows: 50, average_rating: 3.1, fans: 200000, title_changes: 6,
    hall_of_fame: [], winners: ['Wrestler of the Year: Ace (20 wins)'] }],
};

it('stays hidden when the season cannot be read', async () => {
  vi.spyOn(api, 'getSeason').mockResolvedValue([] as unknown as SeasonView);
  const { container } = renderWithQuery(<SeasonPanel worldId="w1" />);
  await waitFor(() => expect(api.getSeason).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('votes, picks a challenge and shows the trophy case', async () => {
  vi.spyOn(api, 'getSeason').mockResolvedValue(base);
  const vote = vi.spyOn(api, 'voteForAward').mockResolvedValue({
    ...base, awards: [{ ...base.awards[0], your_vote: 'm2' }],
  });
  const pick = vi.spyOn(api, 'pickChallenge').mockResolvedValue(base);
  renderWithQuery(<SeasonPanel worldId="w1" />);
  expect(await screen.findByText('The 2027 season')).toBeTruthy();
  expect(screen.getByText('2026: Run a 4-star show')).toBeTruthy();
  expect(screen.getByText('4 of 10')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Cole vs Dax' }));
  await waitFor(() => expect(vote).toHaveBeenCalledWith('w1', 'aw1', 'm2'));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Cole vs Dax' }).getAttribute('aria-pressed')).toBe('true'));
  fireEvent.click(screen.getByRole('button', { name: 'Sell out a show' }));
  await waitFor(() => expect(pick).toHaveBeenCalledWith('w1', 'sellout'));
});

it('shows winners once the awards are announced and no challenges for a watcher', async () => {
  vi.spyOn(api, 'getSeason').mockResolvedValue({
    ...base, challenges: null, trophies: [],
    awards: [{ ...base.awards[0], status: 'awarded', voting_open: false, winner_id: 'm1', winner_label: 'Ace vs Bolt',
      tally: { m1: { writers: 5, fans: 5, people: 0, votes: 0, total: 10 } } }],
  });
  renderWithQuery(<SeasonPanel worldId="w1" />);
  expect(await screen.findByText('Ace vs Bolt')).toBeTruthy();
  expect(screen.queryByText(/Your challenges/)).toBeNull();
  expect(screen.queryByRole('group', { name: 'Vote for Match of the Year' })).toBeNull();
});
