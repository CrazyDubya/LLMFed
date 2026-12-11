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
    world: { name: 'My Wrestling World', is_multiplayer: true, max_players: 4 },
  }));
});

it('joins a friend\'s world as a promoter with the invite code', async () => {
  const calls = stubApi({
    'POST /game/players': () => Response.json(
      { id: 'p-2', world_id: 'shared-1', player_type: 'promoter', federation_id: 'fed-2' }, { status: 201 },
    ),
  });
  render(<App />);

  const form = within(await screen.findByRole('form', { name: 'Join a shared world' }));
  fireEvent.change(form.getByLabelText('World ID'), { target: { value: ' shared-1 ' } });
  fireEvent.change(form.getByLabelText('Invite code'), { target: { value: 'ABCD1234' } });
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
    'POST /game/players': () => Response.json(
      { message: 'That invite is for watching this world, not playing in it.' }, { status: 403 },
    ),
  });
  render(<App />);

  const form = within(await screen.findByRole('form', { name: 'Join a shared world' }));
  fireEvent.change(form.getByLabelText('World ID'), { target: { value: 'shared-1' } });
  fireEvent.change(form.getByLabelText('Invite code'), { target: { value: 'WATCH999' } });
  fireEvent.click(form.getByRole('button', { name: 'Join world' }));

  expect((await form.findByRole('alert')).textContent)
    .toBe('That invite is for watching this world, not playing in it.');
});

it('starts watching with a watch invite, then lists the world to watch again', async () => {
  const calls = stubApi({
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

  const form = within(await screen.findByRole('form', { name: 'Join a shared world' }));
  fireEvent.change(form.getByLabelText('World ID'), { target: { value: 'shared-1' } });
  fireEvent.change(form.getByLabelText('Invite code'), { target: { value: 'WATCH999' } });
  fireEvent.change(form.getByLabelText('Join as'), { target: { value: 'watch' } });
  expect(form.queryByLabelText('Federation name')).toBeNull();
  fireEvent.click(form.getByRole('button', { name: 'Start watching' }));

  expect(await screen.findByRole('heading', { name: 'Rival Nights' })).toBeDefined();
  expect(window.location.pathname).toBe('/watch/shared-1');
  expect(await screen.findByText('Harbor Pro signs a star')).toBeDefined();
  expect(calls.find(c => c.method === 'POST')!.body).toEqual({ invite_code: 'WATCH999' });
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
