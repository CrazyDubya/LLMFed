// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import ShowViewerPage from './ShowViewerPage';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

it('shows only the missing-show error and links directly to the Shows Hub', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json(
    { message: 'Show not found' }, { status: 404 },
  )));

  render(
    <MemoryRouter initialEntries={['/show/missing-show']}>
      <Routes>
        <Route path="/show/:showId" element={<ShowViewerPage />} />
        <Route path="/shows" element={<h1>Shows Hub</h1>} />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByText('Show not found')).toBeDefined();
  expect(screen.queryByRole('heading', { name: 'Show' })).toBeNull();
  expect(screen.queryByText('No segments on this show yet.')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Back' })).toBeNull();
  const link = screen.getByRole('link', { name: 'Back to Shows Hub' });
  expect(link.getAttribute('href')).toBe('/shows');
  fireEvent.click(link);
  expect(await screen.findByRole('heading', { name: 'Shows Hub' })).toBeDefined();
});

it('keeps the show header and empty-card message for a valid empty show', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    show: { name: 'Empty Show' }, segments: [],
  })));

  render(
    <MemoryRouter initialEntries={['/show/empty-show']}>
      <Routes>
        <Route path="/show/:showId" element={<ShowViewerPage />} />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByRole('heading', { name: 'Empty Show' })).toBeDefined();
  expect(screen.getByText('No segments on this show yet.')).toBeDefined();
  expect(screen.getByRole('button', { name: 'Back' })).toBeDefined();
  expect(screen.queryByRole('alert')).toBeNull();
});

function renderCard(isCompleted: boolean) {
  const responses: Record<string, unknown> = {
    '/game/shows/booked-show/card': {
      show: { name: 'Booked Show', is_completed: isCompleted },
      segments: [
        { id: 'first', segment_type: 'match', match_id: 'unrun', participants: [] },
        ...(isCompleted
          ? [{ id: 'second', segment_type: 'match', match_id: 'finished', participants: [] }]
          : []),
      ],
    },
    '/game/matches/unrun': { id: 'unrun', match_type: 'singles', is_completed: false },
    '/game/matches/finished': {
      id: 'finished', match_type: 'singles', is_completed: true,
      finish_description: 'Healthy A wins by pinfall.', finish_type: 'pinfall',
    },
  };
  vi.stubGlobal('fetch', vi.fn(async (path: string) => path in responses
    ? Response.json(responses[path])
    : new Response(null, { status: 404 })));

  render(
    <MemoryRouter initialEntries={['/show/booked-show']}>
      <Routes>
        <Route path="/show/:showId" element={<ShowViewerPage />} />
      </Routes>
    </MemoryRouter>,
  );
}

it('labels an incomplete bout on a completed show as Did not run and keeps the finished bout result', async () => {
  renderCard(true);

  expect(await screen.findByRole('heading', { name: 'Show Complete' })).toBeDefined();
  expect(screen.getByText('Did not run')).toBeDefined();
  expect(screen.queryByText('Awaiting simulation...')).toBeNull();
  expect(screen.getByText('Healthy A wins by pinfall.')).toBeDefined();
  expect(screen.getByRole('button', { name: 'Full Play-by-Play' })).toBeDefined();
});

it('still labels an incomplete bout on an upcoming show as awaiting simulation', async () => {
  renderCard(false);

  expect(await screen.findByText('Awaiting simulation...')).toBeDefined();
  expect(screen.queryByText('Did not run')).toBeNull();
});

it('shows the booked speaker and optional target on a completed card', async () => {
  const promo = { segment_type: 'promo', description: 'Promo segment', participants: [], rating: 3.5 };
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    show: { name: 'Booked Show', is_completed: true },
    segments: [
      {
        ...promo, id: 'targeted',
        promo_speaker: { wrestler_id: 'rex', name: 'Rex Mason' },
        promo_target: { wrestler_id: 'kai', name: 'Kai Storm' },
      },
      {
        ...promo, id: 'solo',
        promo_speaker: { wrestler_id: 'nova', name: 'Nova Reyes' },
        promo_target: null,
      },
      { ...promo, id: 'unlinked' },
    ],
  })));

  render(
    <MemoryRouter initialEntries={['/show/booked-show']}>
      <Routes>
        <Route path="/show/:showId" element={<ShowViewerPage />} />
      </Routes>
    </MemoryRouter>,
  );

  expect(await screen.findByText('Rex Mason · Target: Kai Storm')).toBeDefined();
  expect(screen.getByText('Nova Reyes')).toBeDefined();
  expect(screen.getByText('Promo segment')).toBeDefined();
});

const segment = (n: number) => ({
  id: `segment-${n}`,
  position: n,
  segment_type: 'match',
  match_id: `match-${n}`,
  description: null,
  planned_duration_minutes: 10,
  actual_duration_minutes: 10,
  rating: null,
  crowd_reaction: null,
  is_completed: true,
  participants: [],
});

const match = (n: number) => ({
  id: `match-${n}`,
  match_type: 'singles',
  stipulation: null,
  is_title_match: false,
  winner_id: null,
  finish_type: 'pinfall',
  finish_description: `Finish of match ${n}`,
  match_rating: null,
  crowd_heat: 50,
  duration_minutes: 10,
  is_completed: true,
});

it('requests every match at once and keeps the ones that load', async () => {
  const pending = new Map<string, (response: Response) => void>();
  vi.stubGlobal('fetch', vi.fn((path: string) => {
    if (path === '/game/shows/show-1/card') {
      return Promise.resolve(Response.json({
        show: { name: 'Parallel Show' },
        segments: [segment(1), segment(2), segment(3)],
      }));
    }
    return new Promise<Response>(resolve => pending.set(path, resolve));
  }));

  render(
    <MemoryRouter initialEntries={['/show/show-1']}>
      <Routes>
        <Route path="/show/:showId" element={<ShowViewerPage />} />
      </Routes>
    </MemoryRouter>,
  );

  await waitFor(() => expect([...pending.keys()]).toEqual([
    '/game/matches/match-1', '/game/matches/match-2', '/game/matches/match-3',
  ]));
  pending.get('/game/matches/match-1')!(Response.json(match(1)));
  pending.get('/game/matches/match-2')!(Response.json({ detail: 'Match not found' }, { status: 404 }));
  pending.get('/game/matches/match-3')!(Response.json(match(3)));

  expect(await screen.findByText('Finish of match 1')).toBeDefined();
  expect(screen.getByText('Finish of match 3')).toBeDefined();
  expect(screen.queryByText('Finish of match 2')).toBeNull();
  expect(screen.getByRole('heading', { name: 'Parallel Show' })).toBeDefined();
});

it.each(['Highlights', 'Full Play-by-Play'])('lets the user retry failed play-by-play in %s', async (mode) => {
  const playByPlay = vi.fn()
    .mockRejectedValueOnce(new TypeError('Failed to fetch'))
    .mockResolvedValueOnce(Response.json({
      spots: [{ tick: 2, description: 'A suplex turns the match around.', highlight_tier: 2 }],
    }));
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/shows/show-1/card') {
      return Response.json({ show: { name: 'Completed Show' }, segments: [segment(1)] });
    }
    if (path === '/game/matches/match-1') return Response.json(match(1));
    if (path === '/game/matches/match-1/play-by-play?highlights_only=false') return playByPlay();
    return new Response(null, { status: 404 });
  }));

  render(
    <MemoryRouter initialEntries={['/show/show-1']}>
      <Routes>
        <Route path="/show/:showId" element={<ShowViewerPage />} />
      </Routes>
    </MemoryRouter>,
  );

  fireEvent.click(await screen.findByRole('button', { name: mode }));

  expect((await screen.findByRole('alert')).textContent).toContain('Could not load play-by-play');
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));

  expect(await screen.findByText('A suplex turns the match around.')).toBeDefined();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull();
  expect(playByPlay).toHaveBeenCalledTimes(2);
});
