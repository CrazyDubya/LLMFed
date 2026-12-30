// @vitest-environment jsdom
import { act, cleanup, configure, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';
import { api } from '../api/client';

// The first visit imports the route chunk before the screen can render.
configure({ asyncUtilTimeout: 4000 });

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function renderBookingBookmark(
  getCard: () => Response,
  roster: { id: string; name: string }[] = [],
  getHistory?: (path: string) => Response | Promise<Response>,
  removeSegment: () => Response | Promise<Response> = async () => new Response(null, { status: 204 }),
) {
  const fetchMock = vi.fn(async (...[path, options]: [string, RequestInit?]) => {
    if (path === '/game/shows/show/card') return getCard();
    if (options?.method === 'DELETE') return removeSegment();
    if (getHistory && path.startsWith('/game/analytics/')) return getHistory(path);
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/federations/fed/roster': roster,
      '/game/federations/fed/championships': [],
    };
    return Response.json(responses[path] ?? {});
  });
  vi.stubGlobal('fetch', fetchMock);
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);
  return fetchMock;
}

const history = {
  total_matches: 7, a_wins: 3, b_wins: 1, draws: 1, other_wins: 2,
  avg_match_rating: 3.75, best_match_rating: 4.5,
};

function renderHistoryBooking(worldId: string, getHistory: (path: string) => Response | Promise<Response>, segments: unknown[] = []) {
  vi.stubGlobal('WebSocket', class { close() {} });
  return renderBookingBookmark(
    () => Response.json({ show: { name: 'Upcoming Show', world_id: worldId, federation_id: 'fed', is_completed: false }, segments }),
    [{ id: 'a', name: 'Atlas' }, { id: 'b', name: 'Blaze' }, { id: 'c', name: 'Crane' }],
    getHistory,
  );
}

const clickWrestler = (name: string) => fireEvent.click(screen.getByRole('button', { name: new RegExp(name) }));

it('previews shared completions, credited wins, draws, other winners, and ratings for singles only', async () => {
  const getHistory = vi.fn(() => Response.json(history));
  renderHistoryBooking('history-world', getHistory);
  await screen.findByRole('button', { name: /Atlas/ });
  clickWrestler('Atlas');
  expect(getHistory).not.toHaveBeenCalled();
  clickWrestler('Blaze');

  const preview = within(screen.getByRole('region', { name: 'Matches featuring both' }));
  expect(await preview.findByText('7 completed matches, including tag and multi-person matches.')).toBeDefined();
  expect(getHistory).toHaveBeenCalledWith('/game/analytics/world/history-world/head-to-head?a=a&b=b');
  expect(preview.getAllByRole('term').map(term => [term.textContent, term.nextElementSibling?.textContent])).toEqual([
    ['Atlas wins', '3'], ['Blaze wins', '1'], ['Draws', '1'], ['Wins by someone else', '2'],
    ['Average rating', '3.75 / 5'], ['Best rating', '4.50 / 5'],
  ]);

  fireEvent.change(screen.getByRole('option', { name: 'Triple Threat' }).closest('select')!, {
    target: { value: 'triple_threat' },
  });
  clickWrestler('Atlas');
  clickWrestler('Blaze');
  clickWrestler('Crane');
  expect(screen.queryByRole('region', { name: 'Matches featuring both' })).toBeNull();
  expect(getHistory).toHaveBeenCalledTimes(1);
});

it('shows an empty history for a fresh pair', async () => {
  renderHistoryBooking('empty-world', () => Response.json({ total_matches: 0 }));
  await screen.findByRole('button', { name: /Atlas/ });
  clickWrestler('Atlas');
  clickWrestler('Crane');

  expect(await screen.findByText('No completed matches feature both wrestlers yet.')).toBeDefined();
});

it.each([
  ['singles', 'triple_threat', true],
  ['cage', 'singles', false],
])('uses the %s slot format for history when the standalone format is %s', async (slotFormat, standaloneFormat, hasHistory) => {
  const getHistory = vi.fn(() => Response.json(history));
  renderHistoryBooking('slot-history-world', getHistory, [{
    id: 'slot', position: 1, segment_type: 'match', slot: { match_type: slotFormat }, participants: [],
  }]);
  await screen.findByRole('button', { name: /Atlas/ });
  fireEvent.change(screen.getByDisplayValue('Singles'), { target: { value: standaloneFormat } });
  fireEvent.click(screen.getByRole('button', { name: 'Fill Slot' }));
  clickWrestler('Atlas');
  clickWrestler('Blaze');

  if (hasHistory) {
    expect(await screen.findByRole('region', { name: 'Matches featuring both' })).toBeDefined();
    expect(getHistory).toHaveBeenCalledWith('/game/analytics/world/slot-history-world/head-to-head?a=a&b=b');
  } else {
    expect(screen.queryByRole('region', { name: 'Matches featuring both' })).toBeNull();
    expect(getHistory).not.toHaveBeenCalled();
  }
});

it('does not show an old pair’s history when its request resolves after the selection changes', async () => {
  let resolveOld!: (response: Response) => void;
  const old = new Promise<Response>(resolve => { resolveOld = resolve; });
  const getHistory = vi.fn((path: string) => (
    path.endsWith('b=b') ? old : Response.json({ total_matches: 0 })
  ));
  const fetchMock = renderHistoryBooking('race-world', getHistory);
  await screen.findByRole('button', { name: /Atlas/ });
  clickWrestler('Atlas');
  clickWrestler('Blaze');
  await waitFor(() => expect(getHistory).toHaveBeenCalledTimes(1));
  const oldSignal = fetchMock.mock.calls.find(([path]) => path.endsWith('a=a&b=b'))?.[1]?.signal;
  expect(oldSignal?.aborted).toBe(false);
  clickWrestler('Blaze');
  clickWrestler('Crane');
  expect(await screen.findByText('No completed matches feature both wrestlers yet.')).toBeDefined();
  expect(oldSignal?.aborted).toBe(true);

  await act(async () => { resolveOld(Response.json(history)); });

  expect(screen.getByText('No completed matches feature both wrestlers yet.')).toBeDefined();
  expect(screen.queryByText('Blaze wins')).toBeNull();
});

it('can retry just the failed history request without disabling match booking', async () => {
  const getHistory = vi.fn()
    .mockImplementationOnce(() => Response.json({ message: 'Unavailable' }, { status: 503 }))
    .mockImplementationOnce(() => Response.json(history));
  renderHistoryBooking('retry-world', getHistory);
  await screen.findByRole('button', { name: /Atlas/ });
  clickWrestler('Atlas');
  clickWrestler('Blaze');

  const alert = await screen.findByRole('alert');
  expect(alert.textContent).toContain('Could not load matchup history.');
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Book Match (2 wrestlers)' }).disabled).toBe(false);
  fireEvent.click(within(alert).getByRole('button', { name: 'Retry' }));
  expect(await screen.findByText('Blaze wins')).toBeDefined();
  expect(getHistory).toHaveBeenCalledTimes(2);
});

it('keeps a completed show bookmark read-only and links to the show viewer', async () => {
  renderBookingBookmark(() => Response.json({
    show: { name: 'Completed Show', is_completed: true },
    segments: [],
  }));

  await screen.findByRole('heading', { name: /Completed Show/ });
  expect(screen.queryByRole('heading', { name: 'Book a Match' })).toBeNull();
  expect(screen.queryByRole('button', { name: /Add Promo Segment/ })).toBeNull();
  expect(screen.getByRole('link', { name: 'View Show' }).getAttribute('href')).toBe('/show/show');
});

const bookedPromo = {
  id: 'promo', segment_type: 'promo', description: 'Promo segment', participants: [],
  promo_speaker: { wrestler_id: 'rex', name: 'Rex Mason' },
};

it('sends one removal request and refreshes only the card once it succeeds', async () => {
  const match = {
    id: 'match', segment_type: 'match', match_id: 'bout', participants: [],
    description: 'Main event bout',
  };
  let segments = [bookedPromo, match];
  let finishRemoval!: () => void;
  const removal = new Promise<Response>(resolve => {
    finishRemoval = () => {
      segments = [bookedPromo];
      resolve(new Response(null, { status: 204 }));
    };
  });
  const fetchMock = renderBookingBookmark(
    () => Response.json({
      show: { name: 'Upcoming Show', is_completed: false, federation_id: 'fed' },
      segments,
    }),
    [],
    undefined,
    () => removal,
  );
  const remove = await screen.findByRole<HTMLButtonElement>('button', { name: 'Remove Main event bout' });
  const removePromo = screen.getByRole<HTMLButtonElement>('button', { name: 'Remove Rex Mason' });
  fireEvent.click(remove);
  expect(remove.disabled).toBe(true);
  expect(removePromo.disabled).toBe(true);
  fireEvent.click(remove);
  fireEvent.click(removePromo);

  const deletes = () => fetchMock.mock.calls.filter(([, options]) => options?.method === 'DELETE');
  expect(deletes()).toEqual([
    ['/game/shows/show/segments/match', expect.objectContaining({ method: 'DELETE' })],
  ]);
  const cardRequests = () => fetchMock.mock.calls.filter(([path]) => path === '/game/shows/show/card');
  expect(cardRequests()).toHaveLength(1);
  await act(async () => finishRemoval());
  expect(cardRequests()).toHaveLength(2);
  expect(fetchMock.mock.calls.filter(([path]) => path.startsWith('/game/federations/') && !path.endsWith('/form') && !path.includes('/road-agents'))).toHaveLength(2);
  expect(fetchMock.mock.calls.filter(([path]) => path === '/game/federations/fed/form')).toHaveLength(1);
  expect(screen.queryByText('Main event bout')).toBeNull();
  expect(removePromo.disabled).toBe(false);
});

it('shows an aired promo as done without offering removal on the open card', async () => {
  renderBookingBookmark(() => Response.json({
    show: { name: 'Live PPV', is_completed: false, federation_id: 'fed' },
    segments: [{ ...bookedPromo, is_completed: true }],
  }));
  expect(await screen.findByText('Rex Mason')).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Remove Rex Mason' })).toBeNull();
  expect(screen.getByText('Done')).toBeDefined();
});

it.each([
  ['completed', { is_completed: true, is_canceled: false, federation_id: 'fed' }],
  ['canceled', { is_completed: false, is_canceled: true, federation_id: 'fed' }],
  ['different federation’s', { is_completed: false, is_canceled: false, federation_id: 'other-fed' }],
])('does not offer removal on a %s card with segments', async (_, status) => {
  renderBookingBookmark(() => Response.json({
    show: { name: 'Show', ...status },
    segments: [bookedPromo],
  }));
  expect(await screen.findByText('Rex Mason')).toBeDefined();
  expect(screen.queryByRole('button', { name: /Remove Rex Mason/ })).toBeNull();
});

it.each([
  ['tick', 'complete'],
  ['connected', 'complete'],
  ['tick', 'canceled'],
  ['connected', 'canceled'],
])('locks the open card on %s when %s without refetching booking lists', async (type, status) => {
  let closed = false;
  const getCard = vi.fn(() => Response.json({
    show: {
      name: 'Live Show', world_id: 'card-world', game_date: '2026-01-03',
      is_completed: closed && status === 'complete', is_canceled: closed && status === 'canceled',
    },
    segments: [],
  }));
  const sockets: TestSocket[] = [];
  class TestSocket {
    readonly url: string;
    onmessage?: (event: { data: string }) => void;
    close = vi.fn();
    constructor(url: string) {
      this.url = url;
      sockets.push(this);
    }
  }
  vi.stubGlobal('WebSocket', TestSocket);
  const fetchMock = renderBookingBookmark(getCard);

  await screen.findByRole('heading', { name: 'Book a Match' });
  expect(screen.getByRole('button', { name: /Add Promo Segment/ })).toBeDefined();
  await waitFor(() => expect(sockets[0]?.onmessage).toBeTypeOf('function'));
  const [socket] = sockets;
  const send = (type: string, game_date?: string, world_id = 'card-world') => act(async () => {
    socket.onmessage!({ data: JSON.stringify({ type, game_date, world_id }) });
  });
  await send('tick', '2026-01-02');
  await send('tick', '2026-01-03', 'other-world');
  expect(getCard).toHaveBeenCalledTimes(1);
  await send('connected');
  expect(getCard).toHaveBeenCalledTimes(2);
  expect(screen.getByRole('heading', { name: 'Book a Match' })).toBeDefined();

  closed = true;
  await send(type, type === 'tick' ? '2026-01-03' : undefined);
  await screen.findByText(`This show is ${status}. Its card can no longer be edited.`);
  expect(screen.queryByRole('heading', { name: 'Book a Match' })).toBeNull();
  expect(screen.queryByRole('button', { name: /Add Promo Segment/ })).toBeNull();
  expect(socket?.url).toMatch(/\/ws\/card-world$/);
  expect(socket?.close).toHaveBeenCalledTimes(1);

  await send('tick', '2026-01-04');
  expect(getCard).toHaveBeenCalledTimes(3);
  // The form guide is read once with the page, not with the booking lists.
  expect(fetchMock.mock.calls.map(([path]) => path).filter(path => path.startsWith('/game/federations/fed/') && !path.endsWith('/form'))).toEqual([
    '/game/federations/fed/roster',
    '/game/federations/fed/championships',
  ]);
});

it('shows only the load error when the bookmarked show is missing', async () => {
  renderBookingBookmark(() => Response.json({ message: 'Show not found' }, { status: 404 }));

  await screen.findByText('Show not found');
  expect(screen.queryByRole('heading', { name: 'Current Card' })).toBeNull();
  expect(screen.queryByRole('heading', { name: 'Book a Match' })).toBeNull();
});

it('sends a booking bookmark without an active world to the saved-game Continue', async () => {
  const fetchMock = vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/worlds/saved-world/my-player': { id: 'player', player_type: 'promoter' },
    };
    return Response.json(responses[path] ?? []);
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('savedWorldId:user', 'saved-world');
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  expect(await screen.findByRole('button', { name: 'Continue' })).toBeDefined();
  expect(window.location.pathname).toBe('/setup');
  expect(fetchMock.mock.calls.some(([path]) => path.startsWith('/game/shows/'))).toBe(false);
});

it('books a promo without a target when the speaker changes to the selected target', async () => {
  const bookPromo = vi.spyOn(api, 'bookPromo');
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show' }, segments: [] },
      '/game/federations/fed/roster': [
        { id: 'a', name: 'First Wrestler' },
        { id: 'b', name: 'Second Wrestler' },
      ],
      '/game/federations/fed/championships': [],
    };
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  fireEvent.click(await screen.findByRole('button', { name: '+ Add Promo Segment' }));
  const speaker = screen.getByRole('option', { name: 'Select wrestler...' }).closest('select')!;
  const target = screen.getByRole('option', { name: 'No target' }).closest('select')!;
  fireEvent.change(speaker, { target: { value: 'a' } });
  fireEvent.change(target, { target: { value: 'b' } });
  expect(target.value).toBe('b');
  fireEvent.change(speaker, { target: { value: 'b' } });
  expect(target.value).toBe('');

  fireEvent.click(screen.getByRole('button', { name: 'Book Promo' }));
  await screen.findByRole('button', { name: '+ Add Promo Segment' });
  expect(bookPromo).toHaveBeenCalledWith('show', 'b', undefined);
});

it('books an attack, which needs a target, through the angle route', async () => {
  const bookAngle = vi.spyOn(api, 'bookAngle').mockResolvedValue({});
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show' }, segments: [] },
      '/game/federations/fed/roster': [
        { id: 'a', name: 'First Wrestler' },
        { id: 'b', name: 'Second Wrestler' },
      ],
      '/game/federations/fed/championships': [],
    };
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  fireEvent.click(await screen.findByRole('button', { name: '+ Add Promo Segment' }));
  fireEvent.change(screen.getByLabelText('Segment'), { target: { value: 'betrayal' } });
  expect(screen.getByLabelText('Turns on the group')).toBeTruthy();
  expect(screen.getByLabelText('Stablemate they turn on')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Segment'), { target: { value: 'attack' } });
  expect(screen.queryByLabelText('Booked promo turn (NPCs only)')).toBeNull();
  fireEvent.change(screen.getByLabelText('Attacker'), { target: { value: 'a' } });
  const book = screen.getByRole('button', { name: 'Book Segment' }) as HTMLButtonElement;
  expect(book.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Target'), { target: { value: 'b' } });
  expect(book.disabled).toBe(false);
  fireEvent.click(book);
  await screen.findByRole('button', { name: '+ Add Promo Segment' });
  expect(bookAngle).toHaveBeenCalledWith('show', 'attack', 'a', 'b', false);
});

it('books a contract signing with how it ends', async () => {
  const bookAngle = vi.spyOn(api, 'bookAngle').mockResolvedValue({});
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show' }, segments: [] },
      '/game/federations/fed/roster': [
        { id: 'a', name: 'First Wrestler' },
        { id: 'b', name: 'Second Wrestler' },
      ],
      '/game/federations/fed/championships': [],
    };
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  fireEvent.click(await screen.findByRole('button', { name: '+ Add Promo Segment' }));
  fireEvent.change(screen.getByLabelText('Segment'), { target: { value: 'signing' } });
  fireEvent.change(screen.getByLabelText('Speaker'), { target: { value: 'a' } });
  fireEvent.change(screen.getByLabelText('Target'), { target: { value: 'b' } });
  fireEvent.change(screen.getByLabelText('How it ends'), { target: { value: 'brawl' } });
  fireEvent.click(screen.getByRole('button', { name: 'Book Segment' }));
  await screen.findByRole('button', { name: '+ Add Promo Segment' });
  expect(bookAngle).toHaveBeenCalledWith('show', 'signing', 'a', 'b', false, 'brawl');
});

it('shows the booked speaker and optional target on the current card', async () => {
  const promo = { segment_type: 'promo', description: 'Promo segment', participants: [] };
  const responses: Record<string, unknown> = {
    '/game/auth/me': { id: 'user', username: 'promoter' },
    '/game/shows/show/card': {
      show: { name: 'Test Show' },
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
    },
    '/game/federations/fed/roster': [],
    '/game/federations/fed/championships': [],
  };
  vi.stubGlobal('fetch', vi.fn(async (path: string) => Response.json(responses[path] ?? {})));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  expect(await screen.findByText('Rex Mason · Target: Kai Storm')).toBeDefined();
  expect(screen.getByText('Nova Reyes')).toBeDefined();
  expect(screen.getByText('Promo segment')).toBeDefined();
});

it.each([
  { change: 'remove the winner', participants: ['b', 'c'], matchType: 'singles', winnerId: undefined },
  { change: 'change the match type', participants: ['a', 'b', 'c'], matchType: 'triple_threat', winnerId: undefined },
  { change: 'remove the opponent', participants: ['a', 'c'], matchType: 'singles', winnerId: 'a' },
])('submits the displayed planned winner after you $change', async ({ change, participants, matchType, winnerId }) => {
  const wrestlers = [
    { id: 'a', name: 'First Wrestler' },
    { id: 'b', name: 'Second Wrestler' },
    { id: 'c', name: 'Third Wrestler' },
  ];
  const bookMatch = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show' }, segments: [] },
      '/game/federations/fed/roster': wrestlers,
      '/game/federations/fed/championships': [],
    };
    if (path === '/game/shows/show/matches') bookMatch(JSON.parse(options.body as string));
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  const firstWrestler = await screen.findByRole('button', { name: /First Wrestler/ });
  const secondWrestler = screen.getByRole('button', { name: /Second Wrestler/ });
  fireEvent.click(firstWrestler);
  fireEvent.click(secondWrestler);
  fireEvent.change(screen.getByRole('option', { name: 'Let it play out' }).closest('select')!, {
    target: { value: 'a' },
  });
  expect(screen.getByRole<HTMLOptionElement>('option', { name: 'First Wrestler' }).selected).toBe(true);

  if (change === 'change the match type') {
    fireEvent.change(screen.getByRole('option', { name: 'Singles' }).closest('select')!, {
      target: { value: 'triple_threat' },
    });
    fireEvent.click(firstWrestler);
    fireEvent.click(secondWrestler);
  } else {
    fireEvent.click(change === 'remove the winner' ? firstWrestler : secondWrestler);
  }
  fireEvent.click(screen.getByRole('button', { name: /Third Wrestler/ }));

  const displayedWinner = winnerId ? 'First Wrestler' : 'Let it play out';
  const selected = screen.getByRole<HTMLOptionElement>('option', { name: displayedWinner }).selected;
  fireEvent.click(screen.getByRole('button', { name: /Book Match/ }));
  await screen.findByRole('button', { name: 'Book Match (0 wrestlers)' });

  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
    participant_ids: participants,
    match_type: matchType,
  }));
  expect(bookMatch.mock.calls[0][0].planned_winner_id).toBe(winnerId);
  expect(selected).toBe(true);
});

it.each([[], [{ id: 'belt', name: 'World Championship' }]].map(championships => ({ championships })))(
  'blocks a title booking before a championship is selected (championships: $championships)',
  async ({ championships }) => {
    const bookMatch = vi.fn();
    vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
      const responses: Record<string, unknown> = {
        '/game/auth/me': { id: 'user', username: 'promoter' },
        '/game/shows/show/card': { show: { name: 'Test Show' }, segments: [] },
        '/game/federations/fed/roster': [
          { id: 'a', name: 'First Wrestler' },
          { id: 'b', name: 'Second Wrestler' },
        ],
        '/game/federations/fed/championships': championships,
      };
      if (path === '/game/shows/show/matches') bookMatch(JSON.parse(options.body as string));
      return Response.json(responses[path] ?? {});
    }));
    Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
      .forEach(([key, value]) => localStorage.setItem(key, value));
    window.history.replaceState(null, '', '/show/show/book');
    render(<App />);

    fireEvent.click(await screen.findByRole('button', { name: /First Wrestler/ }));
    fireEvent.click(screen.getByRole('button', { name: /Second Wrestler/ }));
    fireEvent.click(screen.getByRole('checkbox', { name: 'Title Match' }));
    const submit = screen.getByRole<HTMLButtonElement>('button', { name: /Book Match/ });

    expect(submit.disabled).toBe(true);
    expect(screen.getByRole('alert').textContent).toBe(championships.length
      ? 'Select a championship to book a title match.'
      : 'No active championships are available for a title match.');
    fireEvent.click(submit);
    expect(bookMatch).not.toHaveBeenCalled();

    if (championships.length) {
      fireEvent.change(screen.getByRole('combobox', { name: 'Championship' }), { target: { value: 'belt' } });
      expect(submit.disabled).toBe(false);
      fireEvent.click(submit);
      expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
        is_title_match: true,
        championship_id: 'belt',
      }));
      await screen.findByRole('checkbox', { name: 'Title Match', checked: false });
    } else {
      fireEvent.click(screen.getByRole('checkbox', { name: 'Title Match' }));
      expect(submit.disabled).toBe(false);
    }
  },
);

it('shows the creative plan’s next challenger for the chosen title', async () => {
  const visionPath = '/game/federations/fed/vision';
  const fetchMock = vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show' }, segments: [] },
      '/game/federations/fed/roster': [{ id: 'a', name: 'First Wrestler' }, { id: 'b', name: 'Second Wrestler' }],
      '/game/federations/fed/championships': [{ id: 'belt', name: 'World Championship' }, { id: 'tv', name: 'TV Title' }],
      [visionPath]: {
        title_pipelines: [
          { championship_id: 'belt', name: 'World Championship', next_challengers: [{ id: 'b', name: 'Second Wrestler' }] },
          { championship_id: 'tv', name: 'TV Title', next_challengers: [] },
        ],
      },
    };
    return Response.json(responses[path] ?? {});
  });
  vi.stubGlobal('fetch', fetchMock);
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  await screen.findByRole('button', { name: /First Wrestler/ });
  expect(fetchMock.mock.calls.some(([path]) => path === visionPath)).toBe(false);
  fireEvent.click(screen.getByRole('checkbox', { name: 'Title Match' }));
  fireEvent.change(screen.getByRole('combobox', { name: 'Championship' }), { target: { value: 'belt' } });
  expect(await screen.findByText('Plan says next challenger: Second Wrestler')).toBeDefined();

  fireEvent.change(screen.getByRole('combobox', { name: 'Championship' }), { target: { value: 'tv' } });
  expect(screen.queryByText(/Plan says next challenger/)).toBeNull();
});

it('filters available match participants case-insensitively across two picks while preserving selection, winner, and matchup preview', async () => {
  const bookMatch = vi.fn();
  const getHistory = vi.fn((path: string) => {
    void path;
    return Response.json(history);
  });
  vi.stubGlobal('WebSocket', class { close() {} });
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/shows/show/matches') {
      bookMatch(JSON.parse(options?.body as string));
      return Response.json({});
    }
    if (path.startsWith('/game/analytics/')) return getHistory(path);
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': {
        show: { name: 'Upcoming Show', world_id: 'search-world', federation_id: 'fed', is_completed: false },
        segments: [
          {
            id: 'existing-match',
            position: 1,
            segment_type: 'match',
            match_id: 'm1',
            participants: [{ wrestler_id: 'booked', name: 'Booked Star', role: 'competitor' }],
          },
        ],
      },
      '/game/federations/fed/roster': [
        { id: 'a', name: 'Atlas Vance', popularity: 84, alignment: 'face', condition: 92, is_injured: false },
        { id: 'b', name: 'Blaze Mercer', popularity: 79, alignment: 'heel', condition: 88, is_injured: false },
        { id: 'c', name: 'Crane Cole', popularity: 81, alignment: 'face', condition: 95, is_injured: false },
        { id: 'booked', name: 'Booked Star', popularity: 85, alignment: 'heel', condition: 90, is_injured: false },
        { id: 'injured', name: 'Injured Star', popularity: 80, alignment: 'face', condition: 40, is_injured: true },
      ],
      '/game/federations/fed/championships': [],
    };
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  const search = await screen.findByRole<HTMLInputElement>('searchbox', { name: 'Search participants' });
  expect(screen.queryByRole('button', { name: 'Clear' })).toBeNull();

  // First pick via uppercase partial search
  fireEvent.change(search, { target: { value: 'CRANE' } });
  expect(screen.getByRole('button', { name: /Crane Cole/ })).toBeDefined();
  expect(screen.queryByRole('button', { name: /Atlas Vance/ })).toBeNull();
  expect(screen.queryByRole('button', { name: /Blaze Mercer/ })).toBeNull();
  clickWrestler('Crane Cole');

  // Second pick via lowercase partial search; first pick stays visible and ordered first
  fireEvent.change(search, { target: { value: 'atla' } });
  expect(screen.getByRole('button', { name: /Crane Cole/ }).getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByRole('button', { name: /Atlas Vance/ })).toBeDefined();
  expect(screen.queryByRole('button', { name: /Blaze Mercer/ })).toBeNull();
  clickWrestler('Atlas Vance');

  expect(screen.getByText('Crane Cole vs Atlas Vance')).toBeDefined();
  const preview = within(screen.getByRole('region', { name: 'Matches featuring both' }));
  expect(await preview.findByText('Crane Cole wins')).toBeDefined();
  expect(getHistory).toHaveBeenCalledWith('/game/analytics/world/search-world/head-to-head?a=c&b=a');

  // Choose planned winner, then change search to an unmatched query; winner, selections, and preview stay intact
  fireEvent.change(screen.getByRole('option', { name: 'Let it play out' }).closest('select')!, {
    target: { value: 'c' },
  });
  fireEvent.change(search, { target: { value: 'zzzz' } });
  expect(screen.getByText('No available wrestlers match "zzzz".')).toBeDefined();
  expect(screen.getByRole('button', { name: /Crane Cole/ }).getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByRole('button', { name: /Atlas Vance/ }).getAttribute('aria-pressed')).toBe('true');
  expect(screen.getByRole<HTMLOptionElement>('option', { name: 'Crane Cole' }).selected).toBe(true);
  expect(screen.getByRole('region', { name: 'Matches featuring both' })).toBeDefined();

  // Booked and injured wrestlers remain excluded even when searched directly
  const participantsGroup = within(screen.getByRole('group', { name: /Participants/ }));
  fireEvent.change(search, { target: { value: 'booked star' } });
  expect(participantsGroup.getByText('No available wrestlers match "booked star".')).toBeDefined();
  expect(participantsGroup.queryByRole('button', { name: /Booked Star/ })).toBeNull();

  fireEvent.change(search, { target: { value: 'injured star' } });
  expect(participantsGroup.getByText('No available wrestlers match "injured star".')).toBeDefined();
  expect(participantsGroup.queryByRole('button', { name: /Injured Star/ })).toBeNull();

  // Clear restores all available wrestlers without dropping selections or winner
  fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
  expect(search.value).toBe('');
  expect(screen.queryByRole('button', { name: 'Clear' })).toBeNull();
  expect(screen.getByRole('button', { name: /Blaze Mercer/ })).toBeDefined();
  expect(screen.getByRole<HTMLOptionElement>('option', { name: 'Crane Cole' }).selected).toBe(true);

  // Booking submits preserved order and winner and clears any active search
  fireEvent.change(search, { target: { value: 'crane' } });
  fireEvent.click(screen.getByRole('button', { name: 'Book Match (2 wrestlers)' }));
  await screen.findByRole('button', { name: 'Book Match (0 wrestlers)' });
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
    participant_ids: ['c', 'a'],
    match_type: 'singles',
    planned_winner_id: 'c',
  }));
  expect(search.value).toBe('');
});

it('lets the guest of a joint supershow book and remove only their own half', async () => {
  vi.stubGlobal('WebSocket', class { close() {} });
  const participants = (a: string, b: string) => [
    { wrestler_id: a, name: a, role: 'competitor', team: null },
    { wrestler_id: b, name: b, role: 'competitor', team: null },
  ];
  const segment = (id: string, position: number, by: string | null, a: string, b: string) => ({
    id, position, segment_type: 'match', match_id: `m-${id}`, planned_duration_minutes: 10,
    is_completed: false, participants: participants(a, b), booked_by_federation_id: by,
  });
  const removeSegment = vi.fn(async () => new Response(null, { status: 204 }));
  renderBookingBookmark(
    () => Response.json({
      show: { name: 'Clash', world_id: 'world', federation_id: 'host', is_completed: false, is_canceled: false },
      segments: [segment('s1', 1, null, 'Hale', 'Ives'), segment('s2', 2, 'fed', 'Atlas', 'Blaze')],
      joint: {
        deal_id: 'deal',
        host: { federation_id: 'host', name: 'Host Pro' },
        guest: { federation_id: 'fed', name: 'Guest Fed' },
        guest_share: 40,
        segments_each: 2,
      },
    }),
    [{ id: 'c', name: 'Crane' }, { id: 'd', name: 'Drake' }],
    undefined,
    removeSegment,
  );

  const banner = await screen.findByRole('region', { name: 'Joint supershow' });
  expect(banner.textContent).toContain('Joint supershow with Host Pro. Each promoter books 2 segments, and you\'ve booked 1 of yours. Guest Fed takes 40% of the gate.');
  expect(screen.getByText("Host Pro's half")).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Remove Hale vs Ives' })).toBeNull();
  expect(screen.queryByRole('region', { name: 'Draft my card' })).toBeNull();
  expect(screen.getByRole('button', { name: /Crane/ })).toBeDefined();

  fireEvent.click(screen.getByRole('button', { name: 'Remove Atlas vs Blaze' }));
  await waitFor(() => expect(removeSegment).toHaveBeenCalledTimes(1));
});

it('edits a booked match in place via PATCH and supports canceling edit mode cleanly', async () => {
  vi.stubGlobal('WebSocket', class { close() {} });
  const initialMatch = {
    id: 'seg-m1',
    position: 1,
    segment_type: 'match',
    match_id: 'm1',
    planned_duration_minutes: 15,
    is_completed: false,
    participants: [
      { wrestler_id: 'a', name: 'Atlas', role: 'competitor', team: null },
      { wrestler_id: 'b', name: 'Blaze', role: 'competitor', team: null },
    ],
    match_type: 'singles',
    stipulation: 'No DQ',
    is_title_match: false,
    championship_id: null,
    planned_winner_id: 'a',
    planned_finish: 'pinfall',
  };
  let currentSegments = [initialMatch];
  const patchCalls: Array<{ path: string; body: any }> = [];

  const fetchMock = vi.fn(async (...[path, options]: [string, RequestInit?]) => {
    if (path === '/game/shows/show/card') {
      return Response.json({
        show: { name: 'Weekly', world_id: 'world', federation_id: 'fed', is_completed: false, is_canceled: false },
        segments: currentSegments,
      });
    }
    if (options?.method === 'PATCH' && path.startsWith('/game/shows/show/segments/')) {
      const body = JSON.parse(String(options.body));
      patchCalls.push({ path, body });
      currentSegments = [{
        ...initialMatch,
        stipulation: body.stipulation,
        planned_winner_id: body.planned_winner_id,
        planned_finish: body.planned_finish,
      }];
      return Response.json(currentSegments[0]);
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/federations/fed/roster': [
        { id: 'a', name: 'Atlas', popularity: 80, alignment: 'face', is_npc: true, condition: 90, is_injured: false },
        { id: 'b', name: 'Blaze', popularity: 75, alignment: 'heel', is_npc: true, condition: 90, is_injured: false },
        { id: 'c', name: 'Crane', popularity: 70, alignment: 'face', is_npc: true, condition: 90, is_injured: false },
      ],
      '/game/federations/fed/championships': [],
    };
    return Response.json(responses[path] ?? {});
  });
  vi.stubGlobal('fetch', fetchMock);
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  const editBtn = await screen.findByRole('button', { name: 'Edit Atlas vs Blaze' });
  fireEvent.click(editBtn);

  expect(screen.getByRole('heading', { name: 'Edit Match #1' })).toBeDefined();
  const stipInput = screen.getByLabelText<HTMLInputElement>('Stipulation (optional)');
  expect(stipInput.value).toBe('No DQ');

  // Cancel resets the form cleanly
  fireEvent.click(screen.getByRole('button', { name: 'Cancel editing match' }));
  expect(screen.getByRole('heading', { name: 'Book a Match' })).toBeDefined();
  expect(stipInput.value).toBe('');

  // Re-open edit, update stipulation and finish, and save
  fireEvent.click(screen.getByRole('button', { name: 'Edit Atlas vs Blaze' }));
  fireEvent.change(stipInput, { target: { value: 'Steel Cage' } });
  fireEvent.change(screen.getByLabelText('Planned Finish'), { target: { value: 'submission' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save Match Changes (2 wrestlers)' }));

  await waitFor(() => expect(patchCalls).toHaveLength(1));
  expect(patchCalls[0]).toEqual({
    path: '/game/shows/show/segments/seg-m1',
    body: expect.objectContaining({
      participant_ids: ['a', 'b'],
      match_type: 'singles',
      stipulation: 'Steel Cage',
      planned_winner_id: 'a',
      planned_finish: 'submission',
    }),
  });
  await screen.findByRole('heading', { name: 'Book a Match' });
});

it('edits a booked promo and angle in place via PATCH', async () => {
  vi.stubGlobal('WebSocket', class { close() {} });
  const segments = [
    {
      id: 'seg-p1',
      position: 1,
      segment_type: 'promo',
      match_id: null,
      description: 'Promo segment',
      planned_duration_minutes: 10,
      is_completed: false,
      participants: [],
      promo_speaker: { wrestler_id: 'a', name: 'Atlas' },
      promo_target: null,
    },
    {
      id: 'seg-a1',
      position: 2,
      segment_type: 'backstage',
      match_id: null,
      description: 'Backstage: Atlas confronts Blaze',
      planned_duration_minutes: 7,
      is_completed: false,
      participants: [],
      angle_kind: 'backstage',
      promo_speaker: { wrestler_id: 'a', name: 'Atlas' },
      promo_target: { wrestler_id: 'b', name: 'Blaze' },
      surprise_type: null,
    },
  ];
  const patchCalls: Array<{ path: string; body: any }> = [];

  const fetchMock = vi.fn(async (...[path, options]: [string, RequestInit?]) => {
    if (path === '/game/shows/show/card') {
      return Response.json({
        show: { name: 'Weekly', world_id: 'world', federation_id: 'fed', is_completed: false, is_canceled: false },
        segments,
      });
    }
    if (options?.method === 'PATCH' && path.startsWith('/game/shows/show/segments/')) {
      patchCalls.push({ path, body: JSON.parse(String(options.body)) });
      return Response.json(segments[0]);
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/federations/fed/roster': [
        { id: 'a', name: 'Atlas', popularity: 80, alignment: 'face', is_npc: true, condition: 90, is_injured: false },
        { id: 'b', name: 'Blaze', popularity: 75, alignment: 'heel', is_npc: true, condition: 90, is_injured: false },
        { id: 'c', name: 'Crane', popularity: 70, alignment: 'face', is_npc: true, condition: 90, is_injured: false },
      ],
      '/game/federations/fed/championships': [],
    };
    return Response.json(responses[path] ?? {});
  });
  vi.stubGlobal('fetch', fetchMock);
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  // Edit promo
  fireEvent.click(await screen.findByRole('button', { name: 'Edit Atlas' }));
  expect(screen.getByText('Edit Promo #1')).toBeDefined();
  fireEvent.change(screen.getByLabelText('Target (optional)'), { target: { value: 'c' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
  await waitFor(() => expect(patchCalls).toHaveLength(1));
  expect(patchCalls[0]).toEqual({
    path: '/game/shows/show/segments/seg-p1',
    body: {
      wrestler_id: 'a',
      target_wrestler_id: 'c',
      turn_wrestler_id: null,
      turn_alignment: null,
    },
  });

  // Edit angle
  fireEvent.click(await screen.findByRole('button', { name: 'Edit Backstage: Atlas confronts Blaze' }));
  expect(screen.getByText('Edit Angle #2')).toBeDefined();
  fireEvent.change(screen.getByLabelText('Segment'), { target: { value: 'attack' } });
  fireEvent.change(screen.getByLabelText('Target'), { target: { value: 'c' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save Changes' }));
  await waitFor(() => expect(patchCalls).toHaveLength(2));
  expect(patchCalls[1]).toEqual({
    path: '/game/shows/show/segments/seg-a1',
    body: {
      angle_kind: 'attack',
      partners: [],
      against: [],
      wrestler_id: 'a',
      target_wrestler_id: 'c',
      surprise: false,
    },
  });
});

it('books a run-in for one side of a singles match', async () => {
  const wrestlers = [
    { id: 'a', name: 'First Wrestler' },
    { id: 'b', name: 'Second Wrestler' },
    { id: 'c', name: 'Third Wrestler' },
  ];
  const bookMatch = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show' }, segments: [] },
      '/game/federations/fed/roster': wrestlers,
      '/game/federations/fed/championships': [],
    };
    if (path === '/game/shows/show/matches') bookMatch(JSON.parse(options.body as string));
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  fireEvent.click(await screen.findByRole('button', { name: /First Wrestler/ }));
  fireEvent.click(screen.getByRole('button', { name: /Second Wrestler/ }));
  fireEvent.change(screen.getByLabelText('Run-in (optional)'), { target: { value: 'c' } });
  fireEvent.change(screen.getByLabelText('To help'), { target: { value: 'b' } });
  expect(screen.getByText(/catches a run-in about one time in four/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: /Book Match/ }));
  await screen.findByRole('button', { name: 'Book Match (0 wrestlers)' });
  expect(bookMatch.mock.calls[0][0].interference).toEqual({ helper_id: 'c', helps_id: 'b' });
});

it('puts a second title on the line when the two champions meet', async () => {
  const bookMatch = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show' }, segments: [] },
      '/game/federations/fed/roster': [
        { id: 'a', name: 'First Wrestler' },
        { id: 'b', name: 'Second Wrestler' },
      ],
      '/game/federations/fed/championships': [
        { id: 'belt', name: 'World Championship', current_holder_id: 'a', is_tag_team: false },
        { id: 'intl', name: 'International Title', current_holder_id: 'b', is_tag_team: false },
      ],
    };
    if (path === '/game/shows/show/matches') bookMatch(JSON.parse(options.body as string));
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  fireEvent.click(await screen.findByRole('button', { name: /First Wrestler/ }));
  fireEvent.click(screen.getByRole('button', { name: /Second Wrestler/ }));
  fireEvent.click(screen.getByRole('checkbox', { name: 'Title Match' }));
  expect(screen.queryByRole('combobox', { name: 'Unify with' })).toBeNull();
  fireEvent.change(screen.getByRole('combobox', { name: 'Championship' }), { target: { value: 'belt' } });
  fireEvent.change(screen.getByRole('combobox', { name: 'Unify with' }), { target: { value: 'intl' } });
  fireEvent.click(screen.getByRole('button', { name: /Book Match/ }));
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({
    championship_id: 'belt', unify_championship_id: 'intl',
  }));
});

it('puts a match on a pay-per-view kickoff', async () => {
  const bookMatch = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Big Show', show_type: 'ppv' }, segments: [] },
      '/game/federations/fed/roster': [
        { id: 'a', name: 'First Wrestler' },
        { id: 'b', name: 'Second Wrestler' },
      ],
      '/game/federations/fed/championships': [],
    };
    if (path === '/game/shows/show/matches') bookMatch(JSON.parse(options.body as string));
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  fireEvent.click(await screen.findByRole('button', { name: /First Wrestler/ }));
  fireEvent.click(screen.getByRole('button', { name: /Second Wrestler/ }));
  fireEvent.click(screen.getByRole('checkbox', { name: /Kickoff pre-show/ }));
  fireEvent.click(screen.getByRole('button', { name: /Book Match/ }));
  expect(bookMatch).toHaveBeenCalledWith(expect.objectContaining({ kickoff: true }));
});

it('lets the promoter pick who referees the match', async () => {
  const bookMatch = vi.fn();
  vi.stubGlobal('fetch', vi.fn(async (path: string, options: RequestInit) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/shows/show/card': { show: { name: 'Test Show' }, segments: [] },
      '/game/federations/fed/roster': [
        { id: 'a', name: 'First Wrestler' },
        { id: 'b', name: 'Second Wrestler' },
      ],
      '/game/federations/fed/referees': { federation_id: 'fed', referees: [
        { id: 'r1', name: 'Earl Davis', trait: 'strict', label: 'Strict', active: true, matches: 12 },
        { id: 'r2', name: 'Tim Rios', trait: 'lenient', label: 'Lenient', active: false, matches: 3 },
      ] },
    };
    if (path === '/game/shows/show/matches') bookMatch(JSON.parse(options.body as string));
    return Response.json(responses[path] ?? {});
  }));
  Object.entries({ token: 'test-token', worldId: 'world', federationId: 'fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/show/show/book');
  render(<App />);

  fireEvent.click(await screen.findByRole('button', { name: /First Wrestler/ }));
  expect(screen.queryByRole('combobox', { name: 'Referee' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /Second Wrestler/ }));
  const picker = await screen.findByRole('combobox', { name: 'Referee' });
  expect([...picker.querySelectorAll('option')].map(o => o.textContent))
    .toEqual(['Whoever is on the rota', 'Earl Davis (Strict)']);
  fireEvent.change(picker, { target: { value: 'r1' } });
  fireEvent.click(screen.getByRole('button', { name: /Book Match/ }));
  await screen.findByRole('button', { name: 'Book Match (0 wrestlers)' });
  expect(bookMatch.mock.calls[0][0].referee_id).toBe('r1');
});
