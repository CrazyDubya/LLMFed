// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import LeagueTablePanel from './LeagueTablePanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('shows the league table and past champions', async () => {
  vi.spyOn(api, 'getLeagueStandings').mockResolvedValue({
    world_id: 'w', year: 2027, league: true, champion: null,
    table: [
      { federation_id: 'a', name: 'Summit', position: 1, points: 5, revenue_rank: 1, average_rating: 3.42, trophies: 2 },
      { federation_id: 'b', name: 'Iron Circuit', position: 2, points: 1, revenue_rank: 2, average_rating: null, trophies: 0 },
    ],
    past_champions: [{ year: 2026, federation_id: 'b', name: 'Iron Circuit', points: 4 }],
  });
  render(<LeagueTablePanel worldId="w" />);
  const rows = await screen.findAllByTestId('league-row');
  expect(rows[0].textContent).toBe('1. Summit5#13.422');
  expect(rows[1].textContent).toContain('-');
  expect(screen.getByTestId('league-champions').textContent).toBe('Champions: 2026 Iron Circuit');
});

it('stays hidden outside a league', async () => {
  const load = vi.spyOn(api, 'getLeagueStandings').mockResolvedValue({
    world_id: 'w', year: 2027, league: false, table: [], champion: null });
  const { container } = render(<LeagueTablePanel worldId="w" />);
  await vi.waitFor(() => expect(load).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});
