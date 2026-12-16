// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import FeudPage from './FeudPage';
import { api } from '../api/client';

vi.mock('../context/GameContext', () => ({ useGame: () => ({ playerType: 'promoter' }) }));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it('tells the feud in order with its package and record', async () => {
  vi.spyOn(api, 'getFeudStory').mockResolvedValue({
    storyline_id: 's1', name: 'Bad Blood', status: 'climax', heat: 88, storyline_type: 'feud',
    start_date: '2026-01-01', end_date: null,
    sides: [{ wrestler_id: 'a', name: 'Ace' }, { wrestler_id: 'b', name: 'Brute' }],
    record: { a: 2, b: 1, no_winner: 0 },
    beats: [
      { date: '2026-01-01', kind: 'start', text: 'Ace and Brute start a feud.' },
      { date: '2026-01-08', kind: 'match', text: 'Match at Mayhem: Ace won.', rating: 3.5, match_id: 'm1', show_id: 'sh1' },
    ],
    packages: [{ show_id: 'p1', show_name: 'Clash', date: '2026-02-01', text: 'Previously, Ace and Brute...', source: 'template' }],
  });
  render(
    <QueryClientProvider client={new QueryClient()}>
      <MemoryRouter initialEntries={['/feuds/s1']}>
        <Routes><Route path="/feuds/:storylineId" element={<FeudPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
  expect(await screen.findByRole('heading', { name: 'Bad Blood' })).toBeTruthy();
  expect(screen.getByTestId('feud-record').textContent).toBe('Ace leads Brute 2 to 1.');
  expect(screen.getByText('Previously, Ace and Brute...')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Match at Mayhem: Ace won.' }).getAttribute('href')).toBe('/show/sh1/page');
});
