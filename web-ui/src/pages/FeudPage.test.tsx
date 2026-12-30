// @vitest-environment jsdom
import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import FeudPage from './FeudPage';
import { api } from '../api/client';

let mockGameState: { playerType: 'promoter' | 'wrestler' | null; federationId?: string | null } = {
  playerType: 'promoter',
  federationId: 'fed-1',
};

vi.mock('../context/GameContext', () => ({ useGame: () => mockGameState }));

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  mockGameState = { playerType: 'promoter', federationId: 'fed-1' };
});

function renderFeudPage() {
  return render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter initialEntries={['/feuds/s1']}>
        <Routes><Route path="/feuds/:storylineId" element={<FeudPage />} /></Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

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
  renderFeudPage();
  expect(await screen.findByRole('heading', { name: 'Bad Blood' })).toBeTruthy();
  expect(screen.getByTestId('feud-record').textContent).toBe('Ace leads Brute 2 to 1.');
  expect(screen.getByText('Previously, Ace and Brute...')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Match at Mayhem: Ace won.' }).getAttribute('href')).toBe('/show/sh1/page');
});

it('shows promoter controls and supports manual resolution when user has write access', async () => {
  vi.spyOn(api, 'getFeudStory').mockResolvedValue({
    storyline_id: 's1', name: 'Road to Gold', status: 'climax', heat: 85, storyline_type: 'championship_chase',
    federation_id: 'fed-1', description: 'Chasing the title.', planned_blowoff: 'Title match at Clash',
    start_date: '2026-01-01', end_date: null, can_edit: true,
    sides: [{ wrestler_id: 'a', name: 'Ace' }, { wrestler_id: 'b', name: 'Brute' }],
    participants: [
      { wrestler_id: 'a', wrestler_name: 'Ace', role: 'protagonist' },
      { wrestler_id: 'b', wrestler_name: 'Brute', role: 'antagonist' },
    ],
    record: { a: 1, b: 1, no_winner: 0 },
    beats: [{ date: '2026-01-01', kind: 'start', text: 'Chasing the title.' }],
    packages: [],
  });
  const advanceSpy = vi.spyOn(api, 'advanceStoryline').mockResolvedValue({
    id: 's1', world_id: 'w1', federation_id: 'fed-1', name: 'Road to Gold',
    storyline_type: 'championship_chase', status: 'resolved', description: 'Chasing the title.',
    heat: 85, start_date: '2026-01-01', end_date: '2026-02-01',
    resolution: 'Ace won clean at Clash.', participants: [],
  });

  renderFeudPage();
  expect(await screen.findByRole('heading', { name: 'Road to Gold' })).toBeTruthy();
  expect(screen.getByText('Title Chase')).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: 'Resolve' }));
  const input = screen.getByPlaceholderText('How did this storyline end?');
  fireEvent.change(input, { target: { value: 'Ace won clean at Clash.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Confirm Resolve' }));

  await waitFor(() => {
    expect(advanceSpy).toHaveBeenCalledWith('s1', {
      status: 'resolved',
      resolution: 'Ace won clean at Clash.',
    });
  });
});

it('remains read-only for wrestler players and unauthorized viewers', async () => {
  mockGameState = { playerType: 'wrestler', federationId: null };
  vi.spyOn(api, 'getFeudStory').mockResolvedValue({
    storyline_id: 's1', name: 'Bad Blood', status: 'active', heat: 70, storyline_type: 'feud',
    federation_id: 'fed-1', start_date: '2026-01-01', end_date: null, can_edit: false,
    sides: [{ wrestler_id: 'a', name: 'Ace' }, { wrestler_id: 'b', name: 'Brute' }],
    record: { a: 0, b: 0, no_winner: 0 },
    beats: [],
    packages: [],
  });

  renderFeudPage();
  expect(await screen.findByRole('heading', { name: 'Bad Blood' })).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Resolve' })).toBeNull();
  expect(screen.queryByRole('button', { name: '+Heat' })).toBeNull();
});
