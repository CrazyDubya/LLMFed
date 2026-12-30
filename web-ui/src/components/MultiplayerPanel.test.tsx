// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor, within } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import type { TurnStatus, WorldInvite } from '../api/client';
import MultiplayerPanel from './MultiplayerPanel';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function turn(overrides: Partial<TurnStatus> = {}): TurnStatus {
  return {
    world_id: 'world-1',
    shared: true,
    tick_mode: 'host',
    current_tick: 3,
    current_game_date: '2026-01-04',
    is_host: true,
    can_advance: true,
    you_are_ready: false,
    players: [
      { name: 'Summit Wrestling', player_type: 'promoter', is_host: true, ready: false, days: null, is_you: true },
      { name: 'Harbor Pro', player_type: 'promoter', is_host: false, ready: false, days: null, is_you: false },
    ],
    ...overrides,
  };
}

function invite(overrides: Partial<WorldInvite> = {}): WorldInvite {
  return {
    id: 'inv-1', world_id: 'world-1', code: 'ABCD1234', expires_at: '2026-12-16T00:00:00',
    max_uses: 1, uses: 0, revoked_at: null, created_at: '2026-12-09T00:00:00', state: 'open', role: 'player',
    ...overrides,
  };
}

type Handler = (options?: RequestInit) => Response | Promise<Response>;

function stubApi(routes: Record<string, Handler>) {
  const calls: { path: string; method: string; body: unknown }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    const method = options?.method ?? 'GET';
    calls.push({ path, method, body: options?.body ? JSON.parse(String(options.body)) : undefined });
    const handler = routes[`${method} ${path}`];
    return handler ? handler(options) : Response.json({ message: 'unexpected' }, { status: 500 });
  }));
  localStorage.setItem('token', 'test-token');
  return calls;
}

it('shows nothing in a world that is not shared', async () => {
  const calls = stubApi({ 'GET /game/worlds/world-1/turn': () => Response.json(turn({ shared: false })) });
  const { container } = renderWithQuery(<MultiplayerPanel worldId="world-1" />);
  await vi.waitFor(() => expect(calls.length).toBe(1));
  expect(container.innerHTML).toBe('');
});

it('lets the host switch to a ready check, make a watch invite and cancel an invite', async () => {
  const onTurnChange = vi.fn();
  const calls = stubApi({
    'GET /game/worlds/world-1/turn': () => Response.json(turn()),
    'GET /game/worlds/world-1/invites': () => Response.json([invite()]),
    'PUT /game/worlds/world-1/turn': () => Response.json(turn({ tick_mode: 'ready' })),
    'POST /game/worlds/world-1/invites': () => Response.json(invite({ id: 'inv-2', code: 'WATCH999', role: 'watch' })),
    'DELETE /game/worlds/world-1/invites/inv-1': () => Response.json(invite({ state: 'revoked' })),
  });
  renderWithQuery(<MultiplayerPanel worldId="world-1" onTurnChange={onTurnChange} />);

  expect(await screen.findByText('ABCD1234')).toBeDefined();
  expect(screen.getByText('You host')).toBeDefined();
  await waitFor(() => expect(onTurnChange).toHaveBeenCalledWith(expect.objectContaining({ is_host: true })));

  fireEvent.click(screen.getByRole('button', { name: 'Ready check' }));
  expect(await screen.findByText(/Waiting on you, Harbor Pro\./)).toBeDefined();

  fireEvent.change(screen.getByLabelText('Invite type'), { target: { value: 'watch' } });
  fireEvent.click(screen.getByRole('button', { name: 'New invite' }));
  expect(await screen.findByText('New watch invite: WATCH999')).toBeDefined();

  fireEvent.click(screen.getByRole('button', { name: 'Cancel invite ABCD1234' }));
  const invites = within(screen.getByRole('list', { name: 'Invites' }));
  expect(await invites.findByText(/Play · revoked/)).toBeDefined();

  expect(calls.filter(c => c.method !== 'GET').map(c => [c.method, c.body])).toEqual([
    ['PUT', { tick_mode: 'ready' }],
    ['POST', { role: 'watch' }],
    ['DELETE', undefined],
  ]);
});

it('lets a guest mark ready for several days and take it back', async () => {
  const guest = turn({
    tick_mode: 'ready', is_host: false, can_advance: false,
    players: [
      { name: 'Summit Wrestling', player_type: 'promoter', is_host: true, ready: true, days: 1, is_you: false },
      { name: 'Harbor Pro', player_type: 'promoter', is_host: false, ready: false, days: null, is_you: true },
    ],
  });
  const onTurnChange = vi.fn();
  const calls = stubApi({
    'GET /game/worlds/world-1/turn': () => Response.json(guest),
    'POST /game/worlds/world-1/ready': () => Response.json({
      advanced: false, tick: null,
      turn: { ...guest, you_are_ready: true, players: guest.players.map(p => (p.is_you ? { ...p, ready: true, days: 3 } : p)) },
    }),
    'DELETE /game/worlds/world-1/ready': () => Response.json(guest),
  });
  renderWithQuery(<MultiplayerPanel worldId="world-1" onTurnChange={onTurnChange} />);

  expect(await screen.findByText('Guest')).toBeDefined();
  expect(screen.queryByRole('button', { name: 'New invite' })).toBeNull();
  await waitFor(() => expect(onTurnChange).toHaveBeenCalledWith(expect.objectContaining({ can_advance: false })));

  fireEvent.change(screen.getByLabelText('Days to advance'), { target: { value: '3' } });
  fireEvent.click(screen.getByRole('button', { name: "I'm ready" }));
  expect(await screen.findByText('You are ready.')).toBeDefined();
  expect(screen.getByText('Ready for 3 days')).toBeDefined();

  fireEvent.click(screen.getByRole('button', { name: 'Not ready yet' }));
  expect(await screen.findByRole('button', { name: "I'm ready" })).toBeDefined();
  expect(calls.filter(c => c.method !== 'GET').map(c => [c.method, c.body])).toEqual([
    ['POST', { days: 3 }],
    ['DELETE', undefined],
  ]);
});

it('says when the last ready mark moved the day on', async () => {
  const ready = turn({ tick_mode: 'ready', is_host: false, can_advance: false });
  stubApi({
    'GET /game/worlds/world-1/turn': () => Response.json(ready),
    'POST /game/worlds/world-1/ready': () => Response.json({ advanced: true, tick: {}, turn: ready }),
  });
  renderWithQuery(<MultiplayerPanel worldId="world-1" />);
  fireEvent.click(await screen.findByRole('button', { name: "I'm ready" }));
  expect(await screen.findByText('Everyone was ready, so the day moved on.')).toBeDefined();
});

it('shows the server message when a ready mark is refused', async () => {
  stubApi({
    'GET /game/worlds/world-1/turn': () => Response.json(turn({ tick_mode: 'ready', is_host: false })),
    'POST /game/worlds/world-1/ready': () => Response.json(
      { message: 'This world advances on the host.' }, { status: 409 },
    ),
  });
  renderWithQuery(<MultiplayerPanel worldId="world-1" />);
  fireEvent.click(await screen.findByRole('button', { name: "I'm ready" }));
  expect((await screen.findByRole('alert')).textContent).toBe('This world advances on the host.');
});

it('copies an open invite as a join link', async () => {
  stubApi({
    'GET /game/worlds/world-1/turn': () => Response.json(turn()),
    'GET /game/worlds/world-1/invites': () => Response.json([invite()]),
  });
  const writeText = vi.fn(async () => {});
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
  renderWithQuery(<MultiplayerPanel worldId="world-1" />);

  fireEvent.click(await screen.findByRole('button', { name: 'Copy link for invite ABCD1234' }));
  await vi.waitFor(() => expect(writeText).toHaveBeenCalledWith(`${window.location.origin}/join/ABCD1234`));
  expect(await screen.findByText('Copied')).toBeDefined();
});

it('lets the host turn on the league clock and shows every player when the world moves next', async () => {
  const clock = { on: true, every_hours: 24, days: 7, next_at: '2026-12-16T00:00:00+00:00', seconds_left: 5 * 3600 + 20 * 60 };
  const calls = stubApi({
    'GET /game/worlds/world-1/turn': () => Response.json(turn({ league_clock: { ...clock, on: false, seconds_left: null } })),
    'GET /game/worlds/world-1/invites': () => Response.json([]),
    'PUT /game/worlds/world-1/league-clock': () => Response.json(turn({ league_clock: clock })),
  });
  renderWithQuery(<MultiplayerPanel worldId="world-1" />);
  const box = await screen.findByRole('checkbox', { name: 'League clock' });
  expect(screen.getByRole('combobox', { name: 'League clock pace' })).toHaveProperty('disabled', true);
  fireEvent.click(box);
  await screen.findByTestId('league-clock-line');
  expect(screen.getByTestId('league-clock-line').textContent).toContain('7 days in 5h 20m');
  expect(calls.find(c => c.method === 'PUT')?.body).toEqual({ on: true, every_hours: 24, days: 7 });
});

it('shows a guest the league clock without the controls', async () => {
  stubApi({
    'GET /game/worlds/world-1/turn': () => Response.json(turn({
      is_host: false, can_advance: false,
      league_clock: { on: true, every_hours: 12, days: 1, next_at: null, seconds_left: 30 },
    })),
  });
  renderWithQuery(<MultiplayerPanel worldId="world-1" />);
  const line = await screen.findByTestId('league-clock-line');
  expect(line.textContent).toContain('1 day in under a minute');
  expect(screen.queryByRole('checkbox', { name: 'League clock' })).toBeNull();
});

it('skips GET /turn when turn is provided as a prop and loads invites directly for shared hosts', async () => {
  const calls = stubApi({
    'GET /game/worlds/world-1/invites': () => Response.json([invite()]),
  });
  renderWithQuery(<MultiplayerPanel worldId="world-1" turn={turn()} />);
  expect(await screen.findByText('ABCD1234')).toBeDefined();
  expect(calls.map(c => `${c.method} ${c.path}`)).toEqual([
    'GET /game/worlds/world-1/invites',
  ]);
});
