// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type RecordBook } from '../api/client';
import { AuthProvider } from '../context/AuthContext';
import { GameProvider } from '../context/GameContext';
import RecordsPage from './RecordsPage';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

const sampleBook: RecordBook = {
  world_id: 'watched-world',
  longest_reigns: [
    { championship_id: 't1', title: 'World Title', wrestler_id: 'w1', wrestler: 'Bolt', days: 180, defenses: 4, current: true },
  ],
  best_matches: [
    {
      match_id: 'm1',
      rating: 4.8,
      show: 'Fall Brawl',
      date: '2026-05-01',
      wrestlers: [{ id: 'w1', name: 'Bolt' }, { id: 'w2', name: 'Ace' }],
    },
  ],
  win_streaks: [{ wrestler_id: 'w1', wrestler: 'Bolt', streak: 9, active: true }],
  most_wins: [{ wrestler_id: 'w1', wrestler: 'Bolt', wins: 22, matches: 25 }],
};

function renderRecords(path: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuthProvider>
        <GameProvider>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path="/records" element={<RecordsPage />} />
            </Routes>
          </MemoryRouter>
        </GameProvider>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

it('loads a watched world record book from the world query param without an active game session', async () => {
  const getBook = vi.spyOn(api, 'getRecordBook').mockResolvedValue(sampleBook);
  renderRecords('/records?world=watched-world');

  expect(await screen.findByRole('heading', { name: 'Record book' })).toBeTruthy();
  expect(getBook).toHaveBeenCalledWith('watched-world', expect.any(AbortSignal));
  expect(screen.getByRole('link', { name: 'Back to Watch' }).getAttribute('href')).toBe('/watch/watched-world');
  expect(screen.getAllByRole('link', { name: 'Bolt' })[0].getAttribute('href')).toBe('/wrestlers/w1');
});

it('shows Pick a world first when neither game context nor world query param is present', () => {
  renderRecords('/records');
  expect(screen.getByText('Pick a world first.')).toBeTruthy();
});
