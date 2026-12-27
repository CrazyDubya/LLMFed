// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type RankedWrestler, type Rankings } from '../api/client';
import RankingsPanel, { movementLabel } from './RankingsPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const row = (over: Partial<RankedWrestler>): RankedWrestler => ({
  wrestler_id: 'w1', name: 'Ada Stone', rank: 1, score: 12.2, wins: 3, losses: 1, draws: 0, avg_rating: 3.5,
  injured: false, movement: 2, new: false, ...over,
});

const view: Rankings = {
  federation_id: 'f', federation: 'Night Fight', as_of: '2026-06-01', window_days: 90,
  divisions: [
    { division: 'men', label: "Men's division", total_ranked: 2,
      champions: [{ wrestler_id: 'c1', name: 'Cole Vance', championship_id: 't1', title: 'World Title' }],
      ranked: [row({ wrestler_id: 'w1', name: 'Ace Ward' }), row({ wrestler_id: 'w2', name: 'Bo Reyes', rank: 2, movement: null, new: true, injured: true })] },
    { division: 'women', label: "Women's division", total_ranked: 0, champions: [], ranked: [] },
  ],
  contenders: [
    { championship_id: 't1', title: 'World Title', division: 'men', champion_id: 'c1', champion: 'Cole Vance',
      contender_id: 'w1', contender: 'Ace Ward', contender_score: 12.2 },
    { championship_id: 't2', title: "Women's Title", division: 'women', champion_id: null, champion: null,
      contender_id: null, contender: null, contender_score: null },
  ],
};

it('lists contenders, champions and the ranked wrestlers with their movement', async () => {
  vi.spyOn(api, 'getRankings').mockResolvedValue(view);
  render(<MemoryRouter><RankingsPanel federationId="f" /></MemoryRouter>);

  const contenders = await screen.findAllByTestId('contender');
  expect(contenders[0].textContent).toContain('World Title: number-one contender Ace Ward');
  expect(contenders[1].textContent).toContain('no contender yet');
  expect(screen.getByText(/World Title champion/).textContent).toContain('Cole Vance');
  const men = screen.getAllByTestId('ranked-men');
  expect(men).toHaveLength(2);
  expect(men[0].textContent).toContain('Ace Ward');
  expect(screen.getByLabelText('up 2')).toBeDefined();
  expect(screen.getByLabelText('new')).toBeDefined();
  expect(men[1].textContent).toContain('injured');
  expect(screen.getByText('Nobody has wrestled in this division lately.')).toBeDefined();
});

it('says movement in words', () => {
  expect(movementLabel(row({ movement: -3 }))).toBe('down 3');
  expect(movementLabel(row({ movement: 0 }))).toBe('no change');
  expect(movementLabel(row({ new: true, movement: null }))).toBe('new');
});

it('shows an error when the rankings cannot be read', async () => {
  vi.spyOn(api, 'getRankings').mockRejectedValue(new Error('boom'));
  render(<MemoryRouter><RankingsPanel federationId="f" /></MemoryRouter>);
  expect((await screen.findByRole('alert')).textContent).toContain('boom');
});
