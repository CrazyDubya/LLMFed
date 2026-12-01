// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';
import { api } from '../api/client';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

function renderBookingBookmark(
  getCard: () => Response,
  removeSegment = async () => new Response(null, { status: 204 }),
) {
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/shows/show/card') return getCard();
    if (options?.method === 'DELETE') return removeSegment();
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'user', username: 'promoter' },
      '/game/federations/fed/roster': [],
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
  expect(fetchMock.mock.calls.filter(([path]) => path.startsWith('/game/federations/'))).toHaveLength(2);
  expect(screen.queryByText('Main event bout')).toBeNull();
  expect(removePromo.disabled).toBe(false);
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
  const [socket] = sockets;
  const send = (type: string, game_date?: string, world_id = 'card-world') => act(async () => {
    socket?.onmessage?.({ data: JSON.stringify({ type, game_date, world_id }) });
  });
  await send('tick', '2026-01-02');
  await send('tick', '2026-01-03', 'other-world');
  expect(getCard).toHaveBeenCalledTimes(1);
  await send('connected');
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
  expect(fetchMock.mock.calls.map(([path]) => path).filter(path => path.startsWith('/game/federations/fed/'))).toEqual([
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
