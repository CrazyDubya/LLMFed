// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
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
