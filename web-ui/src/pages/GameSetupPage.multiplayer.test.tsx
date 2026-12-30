// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

type Handler = (body: unknown) => Response;

function stubApi(routes: Record<string, Handler>) {
  const calls: { path: string; method: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    const method = options?.method ?? 'GET';
    const body = options?.body ? JSON.parse(String(options.body)) : undefined;
    calls.push({ path, method, body });
    const handler = routes[`${method} ${path.split('?')[0]}`];
    if (handler) return handler(body);
    if (path === '/game/auth/me') return Response.json({ id: 'user-1', username: 'host' });
    if (path.startsWith('/worlds/shared-1/shows?')) {
      return Response.json({ shows: [], counts: { all: 0, completed: 0, upcoming: 0 } });
    }
    if (path.endsWith('/audience')) return Response.json({ current: null, shows: [] });
    return Response.json([]);
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  window.history.replaceState(null, '', '/setup');
  return calls;
}

it('starts a shared world when asked', async () => {
  const calls = stubApi({
    'POST /game/new-game': () => Response.json(
      { id: 'p-1', world_id: 'shared-1', player_type: 'promoter', federation_id: 'fed-1' }, { status: 201 },
    ),
  });
  render(<App />);

  fireEvent.click(await screen.findByRole('checkbox', { name: /Shared world/ }));
  fireEvent.click(screen.getByRole('button', { name: /Promoter Mode/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Start as Promoter' }));

  await vi.waitFor(() => expect(calls.some(c => c.path === '/game/new-game')).toBe(true));
  const created = calls.find(c => c.path === '/game/new-game')!;
  expect(created.body).toEqual(expect.objectContaining({
    world: {
      name: 'My Wrestling World', is_multiplayer: true, max_players: 5, world_config: { starter_rosters: true },
    },
  }));
});

it('lets the host pick how many play and start everyone empty', async () => {
  const calls = stubApi({
    'POST /game/new-game': () => Response.json(
      { id: 'p-1', world_id: 'shared-1', player_type: 'promoter', federation_id: 'fed-1' }, { status: 201 },
    ),
  });
  render(<App />);

  expect(screen.queryByLabelText('Players, including you')).toBeNull();
  fireEvent.click(await screen.findByRole('checkbox', { name: /Shared world/ }));
  fireEvent.change(screen.getByLabelText('Players, including you'), { target: { value: '3' } });
  fireEvent.click(screen.getByRole('checkbox', { name: /Starter rosters/ }));
  fireEvent.click(screen.getByRole('button', { name: /Promoter Mode/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Start as Promoter' }));

  await vi.waitFor(() => expect(calls.some(c => c.path === '/game/new-game')).toBe(true));
  expect((calls.find(c => c.path === '/game/new-game')!.body as { world: unknown }).world)
    .toEqual({ name: 'My Wrestling World', is_multiplayer: true, max_players: 3 });
});

const preview = (overrides: Record<string, unknown> = {}) => () => Response.json({
  code: 'ABCD1234', world_id: 'shared-1', world_name: 'Rival Nights', current_game_date: '2026-02-01',
  role: 'player', state: 'open', expires_at: '2026-02-08T00:00:00', you: null, ...overrides,
});

async function lookUp(tab: 'Join' | 'Watch', pasted: string) {
  fireEvent.click(await screen.findByRole('tab', { name: tab }));
  const form = within(screen.getByRole('form', { name: tab === 'Join' ? 'Join a shared world' : 'Watch a shared world' }));
  fireEvent.change(form.getByLabelText('Invite link or code'), { target: { value: pasted } });
  fireEvent.click(form.getByRole('button', { name: 'Look it up' }));
}

it('joins a friend\'s world as a promoter from a pasted invite link', async () => {
  const calls = stubApi({
    'GET /game/invites/ABCD1234': preview(),
    'POST /game/players': () => Response.json(
      { id: 'p-2', world_id: 'shared-1', player_type: 'promoter', federation_id: 'fed-2' }, { status: 201 },
    ),
  });
  render(<App />);

  await lookUp('Join', ' https://llmfed.example/join/ABCD1234 ');
  const form = within(await screen.findByRole('form', { name: 'Join Rival Nights' }));
  fireEvent.change(form.getByLabelText('Federation name'), { target: { value: 'Harbor Pro' } });
  fireEvent.click(form.getByRole('button', { name: 'Join world' }));

  await vi.waitFor(() => expect(window.location.pathname).toBe('/promoter'));
  expect(calls.find(c => c.path === '/game/players')!.body).toEqual({
    world_id: 'shared-1', invite_code: 'ABCD1234', player_type: 'promoter', federation_name: 'Harbor Pro',
  });
  expect(localStorage.getItem('worldId')).toBe('shared-1');
});

it('shows why a join was refused', async () => {
  stubApi({
    'GET /game/invites/ABCD1234': preview(),
    'POST /game/players': () => Response.json(
      { message: 'That invite has already been used.' }, { status: 403 },
    ),
  });
  render(<App />);

  await lookUp('Join', 'ABCD1234');
  const form = within(await screen.findByRole('form', { name: 'Join Rival Nights' }));
  fireEvent.click(form.getByRole('button', { name: 'Join world' }));

  expect((await form.findByRole('alert')).textContent).toBe('That invite has already been used.');
});

it('says when an invite is used up or matches no world', async () => {
  stubApi({
    'GET /game/invites/USED1': preview({ code: 'USED1', state: 'used' }),
    'GET /game/invites/NOPE': () => Response.json({ message: 'Not found' }, { status: 404 }),
  });
  render(<App />);

  await lookUp('Join', 'USED1');
  expect((await screen.findByRole('alert')).textContent).toContain('already been used');
  expect(screen.queryByRole('button', { name: 'Join world' })).toBeNull();

  await lookUp('Join', 'NOPE');
  expect((await screen.findByRole('alert')).textContent).toContain("doesn't match any world");
});

it('starts watching with a watch invite, then lists the world to watch again', async () => {
  const calls = stubApi({
    'GET /game/invites/WATCH999': preview({ code: 'WATCH999', role: 'watch' }),
    'POST /game/worlds/shared-1/spectators': () => Response.json(
      { user_id: 'user-1', username: 'host', since: null, is_you: true }, { status: 201 },
    ),
    'GET /game/worlds/shared-1': () => Response.json({
      id: 'shared-1', name: 'Rival Nights', is_multiplayer: true, max_players: 4,
      current_game_date: '2026-02-01', current_tick: 30, is_active: true,
    }),
    'GET /game/worlds/shared-1/news': () => Response.json([
      { id: 'n1', headline: 'Harbor Pro signs a star', body: 'Big news.', category: 'signing',
        game_date: '2026-02-01', is_kayfabe: false, source: 'dirt sheet' },
    ]),
    'GET /game/worlds/shared-1/promotion-war': () => Response.json({
      world_id: 'shared-1', game_date: '2026-02-01', since: '2025-11-09', weeks: 12,
      promotions: [], head_to_head: [], recent_weeks: [],
    }),
  });
  render(<App />);

  await lookUp('Watch', 'WATCH999');
  expect(await screen.findByText('An invite to watch this world.', { exact: false })).toBeDefined();
  expect(screen.queryByLabelText('Federation name')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Start watching' }));

  expect(await screen.findByRole('heading', { name: 'Rival Nights' })).toBeDefined();
  expect(window.location.pathname).toBe('/watch/shared-1');
  expect(await screen.findByText('Harbor Pro signs a star')).toBeDefined();
  expect(calls.find(c => c.method === 'POST')!.body).toEqual({ invite_code: 'WATCH999' });
});

it('an invite link opens the join page, through sign-in when signed out', async () => {
  const calls = stubApi({
    'GET /game/invites/ABCD1234': preview(),
    'POST /game/auth/login': () => Response.json({ access_token: 'new-token', user: { id: 'user-2', username: 'guest' } }),
  });
  localStorage.removeItem('token');
  window.history.replaceState(null, '', '/join/ABCD1234');
  render(<App />);

  fireEvent.change(await screen.findByPlaceholderText(/username/i), { target: { value: 'guest' } });
  fireEvent.change(screen.getByPlaceholderText(/password/i), { target: { value: 'secret-pass' } });
  fireEvent.submit(screen.getByPlaceholderText(/password/i).closest('form')!);

  expect(await screen.findByRole('form', { name: 'Join Rival Nights' })).toBeDefined();
  expect(window.location.pathname).toBe('/join/ABCD1234');
  // The app may show an invite it already read a moment ago, then ask again.
  await vi.waitFor(() => expect(calls.some(c => c.path === '/game/invites/ABCD1234')).toBe(true));
});

it('an invite link for a world you are already in offers to open it', async () => {
  stubApi({ 'GET /game/invites/ABCD1234': preview({ you: 'player' }) });
  window.history.replaceState(null, '', '/join/ABCD1234');
  render(<App />);

  expect(await screen.findByText("You're already in this world.")).toBeDefined();
  expect(screen.getByRole('button', { name: 'Open it' })).toBeDefined();
});

it('lets a watcher stop watching', async () => {
  const calls = stubApi({
    'GET /game/worlds/shared-1': () => Response.json({
      id: 'shared-1', name: 'Rival Nights', is_multiplayer: true, max_players: 4,
      current_game_date: '2026-02-01', current_tick: 30, is_active: true,
    }),
    'DELETE /game/worlds/shared-1/spectators/user-1': () => new Response(null, { status: 204 }),
  });
  window.history.replaceState(null, '', '/watch/shared-1');
  render(<App />);

  fireEvent.click(await screen.findByRole('button', { name: 'Stop watching' }));
  await vi.waitFor(() => expect(window.location.pathname).toBe('/setup'));
  expect(calls.some(c => c.method === 'DELETE' && c.path === '/game/worlds/shared-1/spectators/user-1')).toBe(true);
});

it('hides the day buttons from a guest who cannot move the day on', async () => {
  stubApi({
    'GET /game/federations/fed-2': () => Response.json({ name: 'Harbor Pro', budget: 50000 }),
    'GET /game/worlds/shared-1/turn': () => Response.json({
      world_id: 'shared-1', shared: true, tick_mode: 'host', current_tick: 3, current_game_date: '2026-01-04',
      is_host: false, can_advance: false, you_are_ready: false,
      players: [{ name: 'Harbor Pro', player_type: 'promoter', is_host: false, ready: false, days: null, is_you: true }],
    }),
  });
  Object.entries({ worldId: 'shared-1', federationId: 'fed-2', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);

  // Every screen says who moves the day on and links to the World screen.
  const waiting = await screen.findByRole('link', { name: 'Waiting on the host to move the day' });
  expect(screen.queryByRole('button', { name: 'Next Day' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Next Week' })).toBeNull();
  fireEvent.click(waiting);
  expect(window.location.pathname).toBe('/promoter/world');
  expect(await screen.findByText('The host moves the day on in this world.')).toBeDefined();
});

it('points a guest in a ready-check world to the World screen to mark ready', async () => {
  stubApi({
    'GET /game/federations/fed-2': () => Response.json({ name: 'Harbor Pro', budget: 50000 }),
    'GET /game/worlds/shared-1/turn': () => Response.json({
      world_id: 'shared-1', shared: true, tick_mode: 'ready', current_tick: 3, current_game_date: '2026-01-04',
      is_host: false, can_advance: false, you_are_ready: false,
      players: [{ name: 'Harbor Pro', player_type: 'promoter', is_host: false, ready: false, days: null, is_you: true }],
    }),
  });
  Object.entries({ worldId: 'shared-1', federationId: 'fed-2', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter/roster');
  render(<App />);

  const link = await screen.findByRole('link', { name: 'Ready check: mark yourself ready' });
  expect(link.getAttribute('href')).toBe('/promoter/world');
  expect(screen.queryByRole('button', { name: 'Next Day' })).toBeNull();
});

it('exposes promoter and wrestler setup form errors via role=alert without moving focus', async () => {
  stubApi({
    'POST /game/new-game': () => Response.json({ message: 'World name already taken' }, { status: 400 }),
  });
  render(<App />);

  fireEvent.click(await screen.findByRole('button', { name: /Promoter Mode/ }));
  const promoterSubmit = screen.getByRole('button', { name: 'Start as Promoter' });
  promoterSubmit.focus();
  fireEvent.click(promoterSubmit);
  expect((await screen.findByRole('alert')).textContent).toBe('World name already taken');
  expect(document.activeElement).toBe(promoterSubmit);

  fireEvent.click(screen.getByRole('button', { name: 'Back' }));
  fireEvent.click(screen.getByRole('button', { name: /Wrestler Mode/ }));
  const wrestlerSubmit = screen.getByRole('button', { name: 'Start as Wrestler' });
  wrestlerSubmit.focus();
  fireEvent.click(wrestlerSubmit);
  expect((await screen.findByRole('alert')).textContent).toBe('World name already taken');
  expect(document.activeElement).toBe(wrestlerSubmit);
});
