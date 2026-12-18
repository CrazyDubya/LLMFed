// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from './App';

afterEach(() => {
  cleanup();
  localStorage.clear();
  document.title = 'LLMFed';
  vi.unstubAllGlobals();
});

function reloadWithStoredSession(fetchSession: typeof fetch) {
  vi.stubGlobal('fetch', fetchSession);
  localStorage.setItem('token', 'test-token');
  window.history.replaceState(null, '', '/setup');
  render(<App />);
}

it.each([
  ['a 503 response', () => Response.json({ message: 'Service unavailable' }, { status: 503 })],
  ['a network failure', () => { throw new TypeError('Failed to fetch'); }],
] as const)('keeps the session on %s and returns to the page after a retry', async (_, fail) => {
  const fetchSession = vi.fn<typeof fetch>()
    .mockImplementationOnce(async () => fail())
    .mockResolvedValueOnce(Response.json({ id: 'account-1', username: 'booker' }))
    .mockResolvedValue(Response.json([]));
  reloadWithStoredSession(fetchSession);

  const retry = await screen.findByRole('button', { name: 'Try again' });
  expect(window.location.pathname).toBe('/setup');
  expect(localStorage.getItem('token')).toBe('test-token');
  expect(screen.queryByRole('heading', { name: 'Your Worlds' })).toBeNull();
  expect(fetchSession).toHaveBeenCalledTimes(1);

  fireEvent.click(retry);

  expect(await screen.findByRole('heading', { name: 'Your Worlds' })).toBeDefined();
  expect(window.location.pathname).toBe('/setup');
  expect(localStorage.getItem('token')).toBe('test-token');
  expect(
    fetchSession.mock.calls
      .filter(([path]) => path === '/game/auth/me')
      .map(([path, options]) => [path, new Headers(options?.headers).get('Authorization')]),
  ).toEqual([
    ['/game/auth/me', 'Bearer test-token'],
    ['/game/auth/me', 'Bearer test-token'],
  ]);
});

it('lets players explicitly sign out from the session retry screen', async () => {
  reloadWithStoredSession(vi.fn(async () => new Response(null, { status: 503 })));
  const signOut = await screen.findByRole('button', { name: 'Sign out' });
  expect(localStorage.getItem('token')).toBe('test-token');

  fireEvent.click(signOut);

  expect(await screen.findByRole('button', { name: 'Sign In' })).toBeDefined();
  expect(window.location.pathname).toBe('/login');
  expect(localStorage.getItem('token')).toBeNull();
});

it('clears the stored session and redirects to login on a 401 response', async () => {
  reloadWithStoredSession(vi.fn(async () => new Response(null, { status: 401 })));

  expect(await screen.findByRole('button', { name: 'Sign In' })).toBeDefined();
  expect(window.location.pathname).toBe('/login');
  expect(localStorage.getItem('token')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Try again' })).toBeNull();
});

it('starts a new game with one request and opens the returned world', async () => {
  const player = { id: 'player-1', world_id: 'world-1', player_type: 'promoter', federation_id: 'promotion-1' };
  const fetchGame = vi.fn(async (path: string, options: RequestInit) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'account-1', username: 'booker' },
      '/game/new-game': player,
      '/game/worlds': { id: player.world_id },
      '/game/players': player,
      '/game/worlds/world-1': { current_game_date: '2026-01-02' },
      '/game/federations/promotion-1': { name: 'Apex Pro Wrestling' },
      '/game/worlds/world-1/federations/promotion-1/audience': { current: null, shows: [] },
    };
    return Response.json(responses[path] ?? [], { status: options.method === 'POST' ? 201 : 200 });
  });
  vi.stubGlobal('fetch', fetchGame);
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  window.history.replaceState(null, '', '/setup');

  render(<App />);
  fireEvent.click(await screen.findByRole('button', { name: /Promoter Mode/ }));
  fireEvent.change(screen.getByPlaceholderText('e.g. Apex Pro Wrestling'), { target: { value: 'Apex Pro Wrestling' } });
  fireEvent.click(screen.getByRole('button', { name: 'Start as Promoter' }));

  await screen.findByRole('heading', { name: 'Apex Pro Wrestling' });
  const submissions = fetchGame.mock.calls.filter(([, options]) => options.method === 'POST');
  expect(submissions.map(([path, options]) => [path, JSON.parse(String(options.body))])).toEqual([
    ['/game/new-game', {
      world: { name: 'My Wrestling World' },
      player: { player_type: 'promoter', federation_name: 'Apex Pro Wrestling', federation_description: '' },
    }],
  ]);
  expect(window.location.pathname).toBe('/promoter');
  expect(localStorage.getItem('worldId')).toBe(player.world_id);
});

it('continues the same saved world after Exit and a reload', async () => {
  const user = { id: 'account-1', username: 'booker' };
  const player = { id: 'player-1', player_type: 'promoter', federation_id: 'promotion-1' };
  const fetchGame = vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': user,
      '/game/worlds/world-1/my-player': player,
      '/game/worlds/world-1': { current_game_date: '2026-01-02' },
      '/game/federations/promotion-1': { name: 'Saved Promotion' },
      '/game/worlds/world-1/federations/promotion-1/audience': { current: null, shows: [] },
    };
    return Response.json(responses[path] ?? []);
  });
  vi.stubGlobal('fetch', fetchGame);
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', 'world-1');
  localStorage.setItem('playerId', player.id);
  localStorage.setItem('playerType', player.player_type);
  localStorage.setItem('federationId', player.federation_id);
  window.history.replaceState(null, '', '/promoter');

  const { unmount } = render(<App />);
  await screen.findByRole('heading', { name: 'Saved Promotion' });
  fireEvent.click(screen.getByRole('button', { name: 'Exit' }));
  expect(screen.getByRole('heading', { name: 'Your Worlds' })).toBeDefined();
  expect(localStorage.getItem('worldId')).toBeNull();
  expect(localStorage.getItem('playerId')).toBeNull();
  unmount();

  render(<App />);
  fireEvent.click(await screen.findByRole('button', { name: 'Continue' }));

  await screen.findByRole('heading', { name: 'Saved Promotion' });
  expect(screen.getByText(/Promoter Mode \| 2026-01-02/)).toBeDefined();
  expect(window.location.pathname).toBe('/promoter');
  expect(localStorage.getItem('worldId')).toBe('world-1');
  expect(localStorage.getItem('playerId')).toBe(player.id);
  expect(fetchGame).toHaveBeenCalledWith('/game/worlds/world-1/my-player', expect.anything());
  expect(fetchGame.mock.calls.some(([path]) => path === '/game/worlds' || path === '/game/players')).toBe(false);
});

it('remembers the original world when opening a server-backed checkpoint on a fresh browser', async () => {
  const user = { id: 'account-1', username: 'booker' };
  const branchPlayer = {
    id: 'player-branch',
    world_id: 'branch-world-1',
    player_type: 'promoter',
    federation_id: 'branch-fed-1',
  };
  const origPlayer = {
    id: 'player-orig',
    world_id: 'orig-world-1',
    player_type: 'promoter',
    federation_id: 'orig-fed-1',
  };
  const checkpoint = {
    snapshot_id: 'snap-1',
    world_id: 'orig-world-1',
    world_name: 'Main Timeline',
    name: 'Before SummerSlam',
    game_date: '2026-01-01',
    tick: 0,
    description: '',
    snapshot_type: 'manual',
    created_at: '2026-01-01T12:00:00Z',
    size_bytes: 512,
    table_counts: {},
  };
  const fetchGame = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/auth/me') return Response.json(user);
    if (path === '/game/snapshots') return Response.json([checkpoint]);
    if (path === '/game/snapshots/restore' && options?.method === 'POST') {
      return Response.json({
        world_id: 'branch-world-1',
        world_name: 'Main Timeline - Before SummerSlam',
        original_world_id: 'orig-world-1',
        game_date: '2026-01-01',
        is_branch: true,
        player: branchPlayer,
      });
    }
    if (path.endsWith('/audience')) return Response.json({ current: null, shows: [] });
    if (path === '/game/worlds/branch-world-1/my-player') return Response.json(branchPlayer);
    if (path === '/game/worlds/orig-world-1/my-player') return Response.json(origPlayer);
    if (path === '/game/worlds/branch-world-1') return Response.json({ current_game_date: '2026-01-01' });
    if (path === '/game/worlds/orig-world-1') return Response.json({ current_game_date: '2026-01-02' });
    if (path === '/game/federations/branch-fed-1') return Response.json({ name: 'Branch Fed' });
    if (path === '/game/federations/orig-fed-1') return Response.json({ name: 'Original Fed' });
    return Response.json([]);
  });
  vi.stubGlobal('fetch', fetchGame);
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  window.history.replaceState(null, '', '/setup');

  render(<App />);
  fireEvent.click(await screen.findByRole('button', { name: 'Open Branch' }));
  await screen.findByRole('heading', { name: 'Branch Fed' });

  fireEvent.click(screen.getByRole('button', { name: 'Exit' }));
  expect(await screen.findByRole('heading', { name: 'Other Timelines' })).toBeDefined();
  expect(screen.getByText('Main Timeline')).toBeDefined();

  fireEvent.click(screen.getByRole('button', { name: 'Reopen' }));
  await screen.findByRole('heading', { name: 'Original Fed' });
  expect(localStorage.getItem('worldId')).toBe('orig-world-1');
});

it('updates document.title across session checking, retry, setup, login, and promoter screens', async () => {
  let resolveInitialSession!: (res: Response) => void;
  const fetchSession = vi.fn<typeof fetch>()
    .mockImplementationOnce(() => new Promise<Response>(resolve => { resolveInitialSession = resolve; }))
    .mockResolvedValueOnce(Response.json({ id: 'account-1', username: 'booker' }))
    .mockResolvedValue(Response.json([]));
  reloadWithStoredSession(fetchSession);

  expect(document.title).toBe('Checking session - LLMFed');

  resolveInitialSession(Response.json({ message: 'Service unavailable' }, { status: 503 }));
  const retry = await screen.findByRole('button', { name: 'Try again' });
  await waitFor(() => {
    expect(document.title).toBe('Session unavailable - LLMFed');
  });

  fireEvent.click(retry);
  expect(await screen.findByRole('heading', { name: 'Your Worlds' })).toBeDefined();
  await waitFor(() => {
    expect(document.title).toBe('Your Worlds - LLMFed');
  });
});

it('updates document.title on login redirect and register mode toggle', async () => {
  reloadWithStoredSession(vi.fn(async () => new Response(null, { status: 401 })));

  expect(await screen.findByRole('button', { name: 'Sign In' })).toBeDefined();
  await waitFor(() => {
    expect(document.title).toBe('Sign in - LLMFed');
  });

  fireEvent.click(screen.getByRole('button', { name: 'Register' }));
  expect(document.title).toBe('Register - LLMFed');

  fireEvent.click(screen.getByRole('button', { name: 'Login' }));
  expect(document.title).toBe('Sign in - LLMFed');
});

it('updates document.title across promoter navigation screens', async () => {
  const user = { id: 'account-1', username: 'booker' };
  const player = { id: 'player-1', player_type: 'promoter', federation_id: 'promotion-1' };
  const fetchGame = vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': user,
      '/game/worlds/world-1': { current_game_date: '2026-01-02' },
      '/game/federations/promotion-1': { name: 'Apex Pro Wrestling' },
      '/game/worlds/world-1/federations/promotion-1/audience': { current: null, shows: [] },
    };
    return Response.json(responses[path] ?? []);
  });
  vi.stubGlobal('fetch', fetchGame);
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', 'world-1');
  localStorage.setItem('playerId', player.id);
  localStorage.setItem('playerType', player.player_type);
  localStorage.setItem('federationId', player.federation_id);
  window.history.replaceState(null, '', '/promoter');

  render(<App />);
  await screen.findByRole('heading', { name: 'Apex Pro Wrestling' });
  await waitFor(() => {
    expect(document.title).toBe('War Room - Apex Pro Wrestling - LLMFed');
  });

  const rosterLinks = screen.getAllByRole('link', { name: /^Roster/ });
  fireEvent.click(rosterLinks[0]);
  expect(document.title).toBe('Roster - Apex Pro Wrestling - LLMFed');
});
