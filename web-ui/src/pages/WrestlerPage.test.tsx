// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type RecordBook, type WrestlerPage as WrestlerPageData } from '../api/client';
import { AuthProvider } from '../context/AuthContext';
import { GameProvider } from '../context/GameContext';
import RecordsPage from './RecordsPage';
import WrestlerPage from './WrestlerPage';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

const ace: WrestlerPageData = {
  wrestler_id: 'ace', world_id: 'w1', name: 'Ace', alignment: 'face', popularity: 72, hometown: 'Reno',
  federation: 'PWW', is_injured: false, finisher: 'Ace Driver', signatures: ['Ace Cutter', 'Big Boot'], is_hall_of_famer: false,
  market_value: { index: 71, band: 'Hot property', parts: { popularity: 72, stars: 65, age: 100, demand: 0 } },
  record: { matches: 4, wins: 3, losses: 1, draws: 0, win_rate: 0.75, avg_rating: 3.25,
    current_streak: { kind: 'loss', count: 1 }, longest_win_streak: 3 },
  titles: [{ championship_id: 't1', title: 'World Title', reign_start: '2026-01-01', reign_end: '2026-02-22',
    days: 52, defenses: 3, current: false }],
  best_matches: [{ match_id: 'm1', rating: 4.5, result: 'win', opponents: ['Brute'], show: 'Mayhem', date: '2026-02-08' }],
  rivals: [{ wrestler_id: 'brute', wrestler: 'Brute', rivalry_heat: 70, matches: 3, chemistry: 3.67,
    record: { wins: 3, losses: 0, draws: 0 } }],
  allies: [{ wrestler_id: 'cole', wrestler: 'Cole', kind: 'tag_partners', matches: 2 }],
  storylines: [{ storyline_id: 'sl', name: 'Bad Blood', status: 'resolved', heat: 40, against: ['Brute'] }],
};

const book: RecordBook = {
  world_id: 'w1',
  longest_reigns: [{ wrestler_id: 'cole', wrestler: 'Cole', championship_id: 't1', title: 'World Title',
    days: 99, defenses: 0, current: true }],
  best_matches: [{ match_id: 'm4', rating: 4.75, wrestlers: [{ id: 'brute', name: 'Brute' }, { id: 'cole', name: 'Cole' }],
    show: 'Show 4', date: '2026-03-01' }],
  win_streaks: [{ wrestler_id: 'ace', wrestler: 'Ace', streak: 3, active: false }],
  most_wins: [{ wrestler_id: 'ace', wrestler: 'Ace', wins: 3, matches: 4 }],
};

function renderAt(path: string) {
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <AuthProvider>
        <GameProvider>
          <MemoryRouter initialEntries={[path]}>
            <Routes>
              <Route path="/wrestlers/:wrestlerId" element={<WrestlerPage />} />
              <Route path="/records" element={<RecordsPage />} />
            </Routes>
          </MemoryRouter>
        </GameProvider>
      </AuthProvider>
    </QueryClientProvider>,
  );
}

it('shows a wrestler\'s record, titles, best matches, rivals and allies', async () => {
  vi.spyOn(api, 'getWrestlerPage').mockResolvedValue(ace);
  renderAt('/wrestlers/ace');
  expect(await screen.findByRole('heading', { name: 'Ace' })).toBeTruthy();
  expect(screen.getByText('face · PWW · Reno · popularity 72')).toBeTruthy();
  expect(screen.getByText(/3-1 in 4 matches, averaging 3.25 stars\. They lost the last match\. Longest win streak: 3\./)).toBeTruthy();
  expect(screen.getByRole('link', { name: 'World Title' }).getAttribute('href')).toBe('/titles/t1');
  expect(screen.getByText('Beat Brute')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Brute' }).getAttribute('href')).toBe('/wrestlers/brute');
  expect(screen.getByText('3-0 · rivalry 70')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Cole' }).getAttribute('href')).toBe('/wrestlers/cole');
  expect(screen.getByRole('link', { name: 'Bad Blood' }).getAttribute('href')).toMatch(/^\/feuds\//);
  expect(screen.getByText(/with Brute/)).toBeTruthy();
  expect(screen.getByTestId('signature-moves').textContent).toBe('Signature moves: Ace Cutter, Big Boot');
  expect(screen.getByTestId('market-value').textContent).toBe('Market value 71/100 (Hot property)');
});

it('says so when a wrestler has no matches yet', async () => {
  vi.spyOn(api, 'getWrestlerPage').mockResolvedValue({
    ...ace, record: { ...ace.record, matches: 0, wins: 0, losses: 0, avg_rating: null,
      current_streak: { kind: null, count: 0 }, longest_win_streak: 0 },
    titles: [], best_matches: [], rivals: [], allies: [], storylines: [],
  });
  renderAt('/wrestlers/ace');
  expect(await screen.findByText('No matches yet.')).toBeTruthy();
  expect(screen.queryByRole('region', { name: 'Titles' })).toBeNull();
});

it('shows the record book with every name opening its page', async () => {
  localStorage.setItem('worldId', 'w1');
  const get = vi.spyOn(api, 'getRecordBook').mockResolvedValue(book);
  vi.spyOn(api, 'getWrestlerPage').mockResolvedValue(ace);
  renderAt('/records');
  expect(await screen.findByText('99 days and counting')).toBeTruthy();
  expect(get.mock.calls[0][0]).toBe('w1');
  expect(screen.getByText('4.75 stars · Show 4 · 2026-03-01')).toBeTruthy();
  expect(screen.getByText('3 of 4')).toBeTruthy();
  fireEvent.click(screen.getAllByRole('link', { name: 'Ace' })[0]);
  expect(await screen.findByRole('heading', { name: 'Ace' })).toBeTruthy();
});
