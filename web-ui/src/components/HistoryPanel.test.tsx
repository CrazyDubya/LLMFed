// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type WorldHistory } from '../api/client';
import HistoryPanel from './HistoryPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const past: WorldHistory = {
  summary: { years: 20, from: 2006, legends: 40, reigns: 90, feuds: 40, hall_of_fame: 12 },
  lineages: [{
    championship_id: 't1', name: 'NWF World Championship', reigns: 31,
    recent: [
      { wrestler_id: 'a', name: 'Ace', start: '2025-10-19', end: null, days: 74, how_won: 'tournament final' },
      { wrestler_id: 'b', name: 'Old Bolt', start: '2024-02-01', end: '2025-10-19', days: 626, how_won: 'pinfall' },
    ],
  }],
  legends: [{ id: 'b', name: 'Old Bolt', retired: '2025-11-01', years: 15, reigns: 6, legacy_score: 140,
    hall_of_famer: false }],
  hall_of_fame: [{ name: 'Golden Hawk', date: '2024-04-01', legacy_score: 124 }],
  feuds: [{ date: '2025-06-28', text: 'Feud of 2025: Ace vs Old Bolt, over a stolen win.' }],
  veterans: [{ id: 'a', name: 'Ace', reigns: 4 }],
};

it('stays hidden for a world with no past', async () => {
  const spy = vi.spyOn(api, 'getWorldHistory').mockResolvedValue({ ...past, summary: null });
  const { container } = render(<HistoryPanel worldId="w1" />);
  await waitFor(() => expect(spy).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('shows the lineages, legends and feuds, and opens a title history', async () => {
  vi.spyOn(api, 'getWorldHistory').mockResolvedValue(past);
  render(<HistoryPanel worldId="w1" />);
  expect(await screen.findByText('History since 2006')).toBeTruthy();
  expect(screen.getByText(/Golden Hawk \(2024\)/)).toBeTruthy();
  expect(screen.getByText(/Ace \(4 reigns\)/)).toBeTruthy();
  expect(screen.getByText(/over a stolen win/)).toBeTruthy();
  expect(screen.queryByText('Old Bolt')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /NWF World Championship/ }));
  expect(screen.getByText('Old Bolt')).toBeTruthy();
  expect(screen.getByText(/2025-10-19 to now/)).toBeTruthy();
});
