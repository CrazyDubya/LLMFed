// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';
import { AuthProvider } from '../context/AuthContext';
import { GameProvider } from '../context/GameContext';
import ShowViewerPage from './ShowViewerPage';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

it('shows only the missing-show error and links directly to the Shows Hub', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json(
    { message: 'Show not found' }, { status: 404 },
  )));

  renderViewer('missing-show');

  expect(await screen.findByText('Show not found')).toBeDefined();
  expect(screen.queryByRole('heading', { name: 'Show' })).toBeNull();
  expect(screen.queryByText('No segments on this show yet.')).toBeNull();
  expect(screen.queryByRole('link', { name: 'Back to your worlds' })).toBeNull();
  const link = screen.getByRole('link', { name: 'Back to Shows Hub' });
  expect(link.getAttribute('href')).toBe('/shows');
  fireEvent.click(link);
  expect(await screen.findByRole('heading', { name: 'Shows Hub' })).toBeDefined();
});

it('keeps the show header and empty-card message for a valid empty show', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    show: { name: 'Empty Show' }, segments: [],
  })));

  renderViewer('empty-show');

  expect(await screen.findByRole('heading', { name: 'Empty Show' })).toBeDefined();
  expect(screen.getByText('No segments on this show yet.')).toBeDefined();
  expect(screen.getByRole('link', { name: 'Back to your worlds' }).getAttribute('href')).toBe('/setup');
  expect(screen.queryByRole('alert')).toBeNull();
});

it('returns to Watch from a directly opened spectator show URL', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    show: { name: 'Watched Show', world_id: 'watched-world' }, segments: [],
  })));

  renderViewer('watched-show', '?watch=watched-world');

  expect(await screen.findByRole('heading', { name: 'Watched Show' })).toBeDefined();
  expect(screen.getByRole('link', { name: 'Back to Watch' }).getAttribute('href')).toBe('/watch/watched-world');
});

it('keeps the loaded card on a transient refresh error but not when the show goes missing', async () => {
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(Response.json({ show: { name: 'Empty Show' }, segments: [] }))
    .mockResolvedValueOnce(Response.json({ message: 'Server error' }, { status: 500 }))
    .mockResolvedValueOnce(Response.json({ message: 'Show not found' }, { status: 404 })));
  const queryClient = renderViewer('empty-show');
  await screen.findByRole('heading', { name: 'Empty Show' });

  const refresh = () => act(() => queryClient.invalidateQueries({ queryKey: ['show-card', 'empty-show'] }));
  await refresh();
  expect(await screen.findByText('Server error')).toBeDefined();
  expect(screen.getByRole('heading', { name: 'Empty Show' })).toBeDefined();

  await refresh();
  await waitFor(() => expect(screen.getByRole('alert').textContent).toBe('Show not found'));
  expect(screen.getByRole('link', { name: 'Back to Shows Hub' })).toBeDefined();
  expect(screen.queryByRole('heading', { name: 'Empty Show' })).toBeNull();
  expect(screen.queryByText('No segments on this show yet.')).toBeNull();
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

  renderViewer('booked-show');
}

function renderViewer(showId = 'show-1', search = '') {
  const queryClient = new QueryClient();
  render(
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <GameProvider>
          <MemoryRouter initialEntries={[`/show/${showId}${search}`]}>
            <Routes>
              <Route path="/show/:showId" element={<ShowViewerPage />} />
              <Route path="/shows" element={<h1>Shows Hub</h1>} />
            </Routes>
          </MemoryRouter>
        </GameProvider>
      </AuthProvider>
    </QueryClientProvider>,
  );
  return queryClient;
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

it('shows a cancellation instead of an empty completed card', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    show: { name: 'Empty Card', is_completed: false, is_canceled: true, attendance: 0, gate_revenue: 0 },
    segments: [],
  })));

  renderViewer('empty-card');

  expect(await screen.findByRole('heading', { name: 'Show Canceled' })).toBeDefined();
  expect(screen.queryByText('No segments on this show yet.')).toBeNull();
  expect(screen.queryByText(/Attendance:/)).toBeNull();
});

it('shows the market and room cost separately from gross gate revenue', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    show: { name: 'Tour', is_completed: true, region: 'Midwest', gate_revenue: 5200, venue_cost: 1500 },
    segments: [{ id: 'promo', segment_type: 'promo', participants: [] }],
  })));
  renderViewer('tour');

  expect(await screen.findByText('Market: Midwest')).toBeTruthy();
  expect(screen.getByText('Gate Revenue')).toBeTruthy();
  expect(screen.getByText('$5,200')).toBeTruthy();
  expect(screen.getByText('Room Cost')).toBeTruthy();
  expect(screen.getByText('$1,500')).toBeTruthy();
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

  renderViewer('booked-show');

  expect(await screen.findByText('Rex Mason · Target: Kai Storm')).toBeDefined();
  expect(screen.getByText('Nova Reyes')).toBeDefined();
  expect(screen.getByText('Promo segment')).toBeDefined();
});

it('shows the executed turn as a promo result', async () => {
  const result = 'SHOCKING HEEL TURN! Rex Mason has turned their back on the fans!';
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({
    show: { name: 'Booked Show', is_completed: true },
    segments: [{
      id: 'turn', segment_type: 'promo', description: 'Promo segment', participants: [],
      promo_speaker: { wrestler_id: 'rex', name: 'Rex Mason' },
      promo_turn_alignment: 'heel', promo_turn_result: result, is_completed: true,
    }],
  })));

  renderViewer('booked-show');

  expect(await screen.findByText(result)).toBeDefined();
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

it.each([
  ['tick', false],
  ['connected', false],
  ['tick', true],
] as const)('refreshes a pending card on %s (detail in flight: %s) and stops after completion', async (eventType, detailInFlight) => {
  let completed = false;
  const showId = detailInFlight ? 'show-with-loading-detail' : 'show-1';
  const getCard = vi.fn(() => Response.json({
    show: { name: 'Live Show', world_id: 'card-world', game_date: '2026-01-03', is_completed: completed },
    segments: [{ ...segment(1), is_completed: completed }],
  }));
  const getMatch = vi.fn((): Response | Promise<Response> => Response.json({
    ...match(1), is_completed: completed, finish_description: completed ? 'Wins by pinfall.' : null,
  }));
  let resolveInitialMatch: ((response: Response) => void) | undefined;
  if (detailInFlight) {
    getMatch.mockImplementationOnce(() => new Promise<Response>(resolve => { resolveInitialMatch = resolve; }));
  }
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/auth/me') return Response.json({ id: 'booker' });
    if (path === `/game/shows/${showId}/card`) return getCard();
    if (path === '/game/matches/match-1') return getMatch();
    return new Response(null, { status: 404 });
  }));
  const sockets: TestSocket[] = [];
  class TestSocket {
    url: string;
    onmessage?: (event: { data: string }) => void;
    close = vi.fn();
    constructor(url: string) {
      this.url = url;
      sockets.push(this);
    }
  }
  vi.stubGlobal('WebSocket', TestSocket);
  localStorage.setItem('token', 'test-token');
  window.history.replaceState(null, '', `/show/${showId}`);
  render(<App />);

  await screen.findByText('Awaiting simulation...');
  const [socket] = sockets;
  const send = (type: string, gameDate?: string) => act(async () => {
    socket?.onmessage?.({ data: JSON.stringify({ type, world_id: 'card-world', game_date: gameDate }) });
  });
  await send('tick', '2026-01-02');
  expect(getCard).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(getMatch).toHaveBeenCalledTimes(1));

  completed = true;
  await send(eventType, eventType === 'tick' ? '2026-01-03' : undefined);
  resolveInitialMatch?.(Response.json({ ...match(1), is_completed: false, finish_description: null }));
  expect(await screen.findByText('Wins by pinfall.')).toBeDefined();
  expect(screen.getByRole('heading', { name: 'Show Complete' })).toBeDefined();
  expect(screen.queryByText('Awaiting simulation...')).toBeNull();
  expect(socket?.url).toMatch(/\/ws\/card-world$/);
  expect(socket?.close).toHaveBeenCalledTimes(1);

  await send('tick', '2026-01-04');
  expect(getCard).toHaveBeenCalledTimes(2);
  expect(getMatch).toHaveBeenCalledTimes(2);
});

it('reads every match and your stars in one request, and keeps the stars you give', async () => {
  const stars = (n: number, yours: number | null) => ({ match_id: `match-${n}`, yours, game: 3, average: null, raters: 0 });
  const paths: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    paths.push(path);
    if (path === '/game/shows/show-1/card') return Response.json({ show: { name: 'Big Show', is_completed: true }, segments: [segment(1), segment(2)] });
    if (path === '/game/shows/show-1/results') return Response.json([1, 2].map(n => ({ ...match(n), my_stars: stars(n, n) })));
    if (path === '/game/matches/match-2/my-stars' && options?.method === 'PUT') return Response.json(stars(2, 4.5));
    return new Response(null, { status: 404 });
  }));
  renderViewer();
  expect(await screen.findByText('Finish of match 2')).toBeDefined();
  const picks = () => screen.getAllByLabelText<HTMLSelectElement>('Your stars').map(pick => pick.value);
  expect(picks()).toEqual(['1', '2']);
  fireEvent.change(screen.getAllByLabelText('Your stars')[1], { target: { value: '4.5' } });
  await waitFor(() => expect(picks()).toEqual(['1', '4.5']));
  expect(paths.filter(path => path.startsWith('/game/matches/'))).toEqual(['/game/matches/match-2/my-stars']);
  expect(paths.filter(path => path.endsWith('/results'))).toHaveLength(1);
});

it('requests every match at once and keeps the ones that load', async () => {
  const pending = new Map<string, (response: Response) => void>();
  vi.stubGlobal('fetch', vi.fn((path: string) => {
    if (path === '/game/shows/show-1/results') return Promise.resolve(new Response(null, { status: 503 })); // so each match is asked for by itself
    if (path === '/game/shows/show-1/card') {
      return Promise.resolve(Response.json({
        show: { name: 'Parallel Show' },
        segments: [segment(1), segment(2), segment(3)],
      }));
    }
    return new Promise<Response>(resolve => pending.set(path, resolve));
  }));

  renderViewer();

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

it('keeps the completed matchup visible on a 503 and retries its details', async () => {
  const getMatch = vi.fn()
    .mockResolvedValueOnce(Response.json({ message: 'Unavailable' }, { status: 503 }))
    .mockResolvedValueOnce(Response.json(match(1)));
  const getOtherMatch = vi.fn(() => Response.json(match(2)));
  const getCard = vi.fn(() => Response.json({
    show: { name: 'Completed Show', is_completed: true },
    segments: [
      {
        ...segment(1),
        participants: [
          { wrestler_id: 'rex', name: 'Rex Mason', role: 'competitor', team: null },
          { wrestler_id: 'kai', name: 'Kai Storm', role: 'competitor', team: null },
        ],
      },
      segment(2),
    ],
  }));
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/shows/show-1/card') return getCard();
    if (path === '/game/matches/match-1') return getMatch();
    if (path === '/game/matches/match-2') return getOtherMatch();
    return new Response(null, { status: 404 });
  }));

  renderViewer();

  await screen.findByText('Finish of match 2');
  const rexLink = screen.getByRole('link', { name: 'Rex Mason' });
  const kaiLink = screen.getByRole('link', { name: 'Kai Storm' });
  expect(rexLink.getAttribute('href')).toBe('/wrestlers/rex');
  expect(kaiLink.getAttribute('href')).toBe('/wrestlers/kai');
  expect(rexLink.closest('p')?.textContent).toBe('Rex Mason vs Kai Storm');
  expect((await screen.findByRole('alert')).textContent).toContain('Could not load match details');
  expect(screen.queryByText('Did not run')).toBeNull();
  expect(screen.queryByText('Awaiting simulation...')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));

  expect(await screen.findByText('Finish of match 1')).toBeDefined();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.getAllByRole('button', { name: 'Full Play-by-Play' })).toHaveLength(2);
  expect(getMatch).toHaveBeenCalledTimes(2);
  expect(getOtherMatch).toHaveBeenCalledTimes(1);
  expect(getCard).toHaveBeenCalledTimes(1);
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

  renderViewer();

  fireEvent.click(await screen.findByRole('button', { name: mode }));

  expect((await screen.findByRole('alert')).textContent).toContain('Could not load play-by-play');
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));

  expect(await screen.findByText('A suplex turns the match around.')).toBeDefined();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Retry' })).toBeNull();
  expect(playByPlay).toHaveBeenCalledTimes(2);
});

function renderWithBooth(commentary: unknown) {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/shows/show-1/card') {
      return Response.json({ show: { name: 'Completed Show' }, segments: [segment(1)] });
    }
    if (path === '/game/matches/match-1') return Response.json(match(1));
    if (path === '/game/matches/match-1/play-by-play?highlights_only=false') {
      return Response.json({
        spots: [
          { index: 0, tick: 1, description: 'Lock-up in the middle.', highlight_tier: 1 },
          { index: 1, tick: 2, description: 'A huge lariat.', highlight_tier: 2 },
          { index: 2, tick: 3, description: 'Rolled up for the win.', highlight_tier: 1, is_finish: true },
        ],
        commentary,
      });
    }
    return new Response(null, { status: 404 });
  }));
  renderViewer();
}

const booth = {
  source: 'template',
  team: {
    pbp: { name: 'Dale Pruitt', style: 'excitable' },
    color: { name: 'Rhonda Vance', style: 'dry', lean: 'heel' },
  },
  intro: [{ speaker: 'pbp', name: 'Dale Pruitt', line: 'Here we go!' }],
  lines: [
    { spot_index: 1, speaker: 'pbp', name: 'Dale Pruitt', line: 'What a lariat!' },
    { spot_index: 2, speaker: 'pbp', name: 'Dale Pruitt', line: 'One, two, three!' },
    { spot_index: 2, speaker: 'color', name: 'Rhonda Vance', line: 'Lucky.' },
  ],
  recap: 'A wins by pinfall.',
  generated_date: null,
};

it('shows the booth calling the highlights, with the finish even when it is not a highlight', async () => {
  renderWithBooth({ ...booth, report: 'Two bruisers left nothing in the locker room.' });
  fireEvent.click(await screen.findByRole('button', { name: 'Highlights' }));

  expect(await screen.findByText('What a lariat!')).toBeDefined();
  expect(screen.getByText('On the call: Dale Pruitt and Rhonda Vance')).toBeDefined();
  expect(screen.getByText('Here we go!')).toBeDefined();
  expect(screen.getByText('Rolled up for the win.')).toBeDefined();
  expect(screen.getByText('Lucky.')).toBeDefined();
  expect(screen.getByText('A wins by pinfall.')).toBeDefined();
  expect(screen.getByText('Two bruisers left nothing in the locker room.')).toBeDefined();
  expect(screen.queryByText('Lock-up in the middle.')).toBeNull();
});

it('turns the booth off and back on', async () => {
  renderWithBooth(booth);
  fireEvent.click(await screen.findByRole('button', { name: 'Full Play-by-Play' }));
  const toggle = await screen.findByRole('checkbox', { name: 'Commentary' });

  fireEvent.click(toggle);
  expect(screen.queryByText('What a lariat!')).toBeNull();
  expect(screen.queryByText('A wins by pinfall.')).toBeNull();
  expect(screen.getByText('A huge lariat.')).toBeDefined();
  expect(screen.getByText('Lock-up in the middle.')).toBeDefined();

  fireEvent.click(toggle);
  expect(screen.getByText('What a lariat!')).toBeDefined();
});

it('shows the play-by-play without a booth when the match has no commentary', async () => {
  renderWithBooth(null);
  fireEvent.click(await screen.findByRole('button', { name: 'Highlights' }));

  expect(await screen.findByText('A huge lariat.')).toBeDefined();
  expect(screen.queryByRole('checkbox', { name: 'Commentary' })).toBeNull();
  expect(screen.queryByText(/On the call/)).toBeNull();
  expect(screen.queryByText('Rolled up for the win.')).toBeNull();
});

it('shows a chant meter for a finished match, shaped by the federation\'s fans', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/shows/show-1/card') {
      return Response.json({
        show: { name: 'Completed Show', world_id: 'w', federation_id: 'f', is_completed: true },
        segments: [{ ...segment(1), participants: [
          { wrestler_id: 'atlas', name: 'Atlas', role: 'competitor', team: null },
          { wrestler_id: 'bolt', name: 'Bolt', role: 'competitor', team: null },
        ] }],
      });
    }
    if (path === '/game/matches/match-1') {
      return Response.json({ ...match(1), winner_id: 'atlas', is_title_match: true, crowd_heat: 90, match_rating: 4.5 });
    }
    if (path === '/game/worlds/w/federations/f/audience/current') {
      return Response.json({ total_population: 900, total_merch_revenue: 0, segments: {
        hardcore: { population: 600, satisfaction: 70 }, casual: { population: 300, satisfaction: 60 },
      } });
    }
    return new Response(null, { status: 404 });
  }));
  renderViewer();

  const meter = await screen.findByRole('region', { name: 'Chant meter' });
  expect(meter.textContent).toContain('Electric crowd');
  expect(meter.textContent).toContain('You deserve it! (for Atlas)');
  await waitFor(() => expect(
    ['This is wrestling!', 'Holy ****!', 'Hardcore! Hardcore!'].some(c => meter.textContent?.includes(c)),
  ).toBe(true));
});

it('splits the play-by-play into the parts of the match and sums up its story', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/shows/show-1/card') {
      return Response.json({ show: { name: 'Completed Show' }, segments: [segment(1)] });
    }
    if (path === '/game/matches/match-1') return Response.json(match(1));
    if (path === '/game/matches/match-1/play-by-play?highlights_only=false') {
      return Response.json({
        spots: [
          { index: 0, tick: 1, description: 'Hot start from the face.', highlight_tier: 1, phase: 'shine' },
          { index: 1, tick: 2, description: 'Dropkick to the floor.', highlight_tier: 1, phase: 'shine' },
          { index: 2, tick: 3, description: 'Cheap shot from the heel.', highlight_tier: 1, phase: 'control' },
          { index: 3, tick: 4, description: 'Rolled up for the win.', highlight_tier: 1, phase: 'finish', is_finish: true },
        ],
        commentary: null,
        story: { beats: ['shine', 'heat'], finish_fit: 'clean blowoff', rating_change: 0.41 },
      });
    }
    return new Response(null, { status: 404 });
  }));
  renderViewer();
  fireEvent.click(await screen.findByRole('button', { name: 'Full Play-by-Play' }));

  expect(await screen.findByText('Hot start from the face.')).toBeDefined();
  expect(screen.getAllByText('Shine')).toHaveLength(1);
  expect(screen.getByText('Heat')).toBeDefined();
  expect(screen.getByText('Finish')).toBeDefined();
  expect(screen.getByText('Hit a shine and heat, clean blowoff (+0.41 stars).')).toBeDefined();
});

it('exposes the top-level error banner via role=alert on a transient refresh error', async () => {
  vi.stubGlobal('fetch', vi.fn()
    .mockResolvedValueOnce(Response.json({ show: { name: 'Empty Show' }, segments: [] }))
    .mockResolvedValueOnce(Response.json({ message: 'Temporary outage' }, { status: 503 })));
  const queryClient = renderViewer('empty-show');
  await screen.findByRole('heading', { name: 'Empty Show' });

  await act(() => queryClient.invalidateQueries({ queryKey: ['show-card', 'empty-show'] }));
  expect((await screen.findByRole('alert')).textContent).toBe('Temporary outage');
});
