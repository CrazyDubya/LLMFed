// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

const base = '/game/worlds/w/federations/f/tournaments';
const cup = {
  tournament_id: 'cup', name: 'Continental Cup', format: 'double_elimination', is_complete: false,
  participant_count: 2, winner_id: null,
  participants: [{ wrestler_id: 'a', name: 'Alice', seed: 1 }, { wrestler_id: 'b', name: 'Bob', seed: 2 }],
  bouts: [{
    match_id: 'opening', stage: 'winners', round_number: 1, match_number: 1, active: true, status: 'ready',
    participant_a_id: 'a', participant_b_id: 'b', winner_id: null,
  }],
};

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

it('books a ready bout only once and displays its actual show card', async () => {
  let finishBooking!: (response: Response) => void;
  const booking = new Promise<Response>(resolve => { finishBooking = resolve; });
  const fetcher = vi.fn(async (path: string) => {
    if (path === '/game/auth/me') return Response.json({ id: 'promoter' });
    if (path === `${base}/cup`) return Response.json(cup);
    if (path.startsWith('/game/federations/f/shows')) {
      return Response.json([{ id: 'night', name: 'Friday Night', game_date: '2026-01-02' }]);
    }
    if (path === '/game/worlds/w') return Response.json({ current_game_date: '2026-01-01' });
    if (path === `${base}/cup/bouts/opening/book`) return booking;
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetcher);
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', 'w');
  localStorage.setItem('federationId', 'f');
  localStorage.setItem('playerType', 'promoter');
  window.history.replaceState(null, '', '/tournaments/cup');
  render(<App />);

  await screen.findByRole('heading', { name: 'Continental Cup' });
  await screen.findByRole('option', { name: /Friday Night/ });
  fireEvent.change(screen.getByRole('combobox', { name: /show/i }), { target: { value: 'night' } });
  const button = screen.getByRole('button', { name: 'Book bout' });
  act(() => { fireEvent.click(button); fireEvent.click(button); });
  expect(fetcher.mock.calls.filter(([path]) => path.endsWith('/book'))).toHaveLength(1);
  expect((screen.getByRole('button', { name: 'Booking…' }) as HTMLButtonElement).disabled).toBe(true);

  await act(async () => finishBooking(Response.json({
    ...cup, bouts: [{ ...cup.bouts[0], status: 'booked', show_id: 'night', show_name: 'Friday Night' }],
  })));
  expect((await screen.findByRole('link', { name: 'Friday Night' })).getAttribute('href')).toBe('/show/night/book');
  expect(screen.queryByRole('button', { name: 'Book bout' })).toBeNull();
});

it('lets the promoter reorder seeds and posts that order', async () => {
  const roster = [['a', 'Alice'], ['b', 'Bob'], ['c', 'Cara']].map(([id, name]) =>
    ({ id, name, is_active: true, world_id: 'w' }));
  const fetcher = vi.fn(async (path: string, init?: RequestInit) => {
    if (path === '/game/auth/me') return Response.json({ id: 'promoter' });
    if (path === `${base}?offset=0`) return Response.json([]);
    if (path === '/game/federations/f/roster') return Response.json(roster);
    if (path === base && init?.method === 'POST') return Response.json(cup);
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetcher);
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', 'w');
  localStorage.setItem('federationId', 'f');
  localStorage.setItem('playerType', 'promoter');
  window.history.replaceState(null, '', '/tournaments');
  render(<App />);

  fireEvent.change(await screen.findByRole('textbox', { name: 'Tournament name' }), { target: { value: 'Spring Cup' } });
  for (const name of ['Alice', 'Bob', 'Cara']) fireEvent.click(await screen.findByRole('checkbox', { name }));
  const seeds = () => within(screen.getByRole('list', { name: 'Seed order' })).getAllByRole('listitem')
    .map(item => item.textContent?.split('Move up')[0]);
  expect(seeds()).toEqual(['Seed 1Alice', 'Seed 2Bob', 'Seed 3Cara']);
  expect((screen.getByRole('button', { name: 'Move up Alice' }) as HTMLButtonElement).disabled).toBe(true);
  expect((screen.getByRole('button', { name: 'Move down Cara' }) as HTMLButtonElement).disabled).toBe(true);

  fireEvent.click(screen.getByRole('button', { name: 'Move up Cara' }));
  fireEvent.click(screen.getByRole('button', { name: 'Move up Cara' }));
  fireEvent.click(screen.getByRole('button', { name: 'Move down Alice' }));
  expect(seeds()).toEqual(['Seed 1Cara', 'Seed 2Bob', 'Seed 3Alice']);
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Move up Alice' }));

  fireEvent.click(screen.getByRole('button', { name: 'Create tournament' }));
  await screen.findByRole('heading', { name: 'Continental Cup' });
  const post = fetcher.mock.calls.find(([path, init]) => path === base && init?.method === 'POST');
  expect(JSON.parse(String(post?.[1]?.body))).toEqual({
    name: 'Spring Cup', format: 'single_elimination', wrestler_ids: ['c', 'b', 'a'],
  });
});

it('creates a six-entrant round-robin league and shows its standings and decider', async () => {
  const federationId = 'league-fed';
  const leagueBase = `/game/worlds/w/federations/${federationId}/tournaments`;
  const roster = ['Alice', 'Bob', 'Cara', 'Dee', 'Eli', 'Finn', 'Gia'].map((name, index) =>
    ({ id: String(index), name, is_active: true, world_id: 'w' }));
  const league = {
    ...cup, name: 'Summer League', format: 'round_robin', participant_count: 6,
    participants: roster.slice(0, 6).map((w, index) => ({ wrestler_id: w.id, name: w.name, seed: index + 1 })),
    standings: [{ wrestler_id: '0', name: 'Alice', wins: 3, draws: 1, losses: 1, points: 10 }],
    bouts: [{
      ...cup.bouts[0], stage: 'decider', entrant_ids: ['0', '1', '2'],
      participant_a_id: '0', participant_b_id: '1',
    }],
  };
  const fetcher = vi.fn(async (path: string, init?: RequestInit) => {
    if (path === '/game/auth/me') return Response.json({ id: 'promoter' });
    if (path === `${leagueBase}?offset=0`) return Response.json([]);
    if (path === `/game/federations/${federationId}/roster`) return Response.json(roster);
    if (path === leagueBase && init?.method === 'POST' || path === `${leagueBase}/cup`) return Response.json(league);
    if (path.startsWith(`/game/federations/${federationId}/shows`)) return Response.json([]);
    if (path === '/game/worlds/w') return Response.json({ current_game_date: '2026-01-01' });
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetcher);
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', 'w');
  localStorage.setItem('federationId', federationId);
  localStorage.setItem('playerType', 'promoter');
  window.history.replaceState(null, '', '/tournaments');
  render(<App />);

  fireEvent.change(await screen.findByRole('textbox', { name: 'Tournament name' }), { target: { value: 'Summer League' } });
  expect(screen.getByRole('option', { name: 'Round robin' })).toBeTruthy();
  fireEvent.change(screen.getByRole('combobox', { name: 'Bracket format' }), { target: { value: 'round_robin' } });
  for (const { name } of roster.slice(0, 6)) fireEvent.click(await screen.findByRole('checkbox', { name }));
  expect((screen.getByRole('checkbox', { name: 'Gia' }) as HTMLInputElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Create tournament' }));
  await screen.findByRole('heading', { name: 'Summer League' });
  const post = fetcher.mock.calls.find(([path, init]) => path === leagueBase && init?.method === 'POST');
  expect(JSON.parse(String(post?.[1]?.body))).toEqual({
    name: 'Summer League', format: 'round_robin', wrestler_ids: ['0', '1', '2', '3', '4', '5'],
  });
  const standings = screen.getByRole('table', { name: 'League standings' });
  expect(within(standings).getByRole('row', { name: 'Alice 3 1 1 10' })).toBeTruthy();
  expect(within(standings).getByRole('link', { name: 'Alice' }).getAttribute('href')).toBe('/wrestlers/0');
  expect(within(screen.getByRole('region', { name: 'First-place decider' })).getByText(/Cara/)).toBeTruthy();
});
