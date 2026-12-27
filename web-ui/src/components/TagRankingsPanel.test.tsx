// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type TagRankings } from '../api/client';
import TagRankingsPanel from './TagRankingsPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const view: TagRankings = {
  federation_id: 'f', as_of: '2026-06-01', window_days: 90, total_ranked: 2,
  ranked: [
    { team_id: 't2', name: 'Bravo', wrestler_ids: ['c', 'd'], score: 6.1, wins: 2, losses: 1, draws: 0, avg_rating: 3, rank: 1, movement: null, new: true },
    { team_id: 't3', name: 'Charlie', wrestler_ids: ['e', 'f'], score: 1.0, wins: 0, losses: 1, draws: 1, avg_rating: null, rank: 2, movement: 0, new: false },
  ],
  titles: [{ championship_id: 'tt', title: 'Tag Titles', champion_team_id: 't1', champion_team: 'Alpha', contender_team_id: 't2', contender_team: 'Bravo' }],
};

it('lists ranked teams and who holds and contends for each tag title', async () => {
  vi.spyOn(api, 'getTagRankings').mockResolvedValue(view);
  render(<TagRankingsPanel federationId="f" />);
  const rows = await screen.findAllByTestId('ranked-team');
  expect(rows.map(r => r.textContent)).toEqual(['1. Bravo2-1 · 6.1', '2. Charlie0-1-1 · 1']);
  expect(screen.getByTestId('tag-title-line').textContent).toBe('Tag Titles: Alpha hold it, Bravo are next in line');
});

it('shows nothing for a promotion with no teams and no tag titles', async () => {
  const get = vi.spyOn(api, 'getTagRankings').mockResolvedValue({ ...view, ranked: [], titles: [] });
  const { container } = render(<TagRankingsPanel federationId="f" />);
  await vi.waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});
