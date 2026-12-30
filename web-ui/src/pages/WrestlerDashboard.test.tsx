// @vitest-environment jsdom
import { act, cleanup, configure, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

// The first visit imports the route chunk before the screen can render.
configure({ asyncUtilTimeout: 4000 });

// The training receipt, not a loading placeholder (which is also a status).
const trainingReceipt = () => screen.queryAllByRole('status').find(el => !(el.textContent ?? '').startsWith('Loading'));

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it('refreshes the world date when the live feed reconnects without another tick', async () => {
  const before = '2026-01-01';
  const after = '2026-01-02';
  let worldDate = before;
  const getWorld = vi.fn(() => Response.json({ current_game_date: worldDate }));
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/worlds/career-world') return getWorld();
    if (path === '/game/auth/me') return Response.json({ id: 'career-user', username: 'career' });
    if (path === '/game/wrestlers/career-wrestler') {
      return Response.json({ wrestler: { name: 'Alex Summit' }, stats: null });
    }
    return Response.json([]);
  }));
  const sockets: TestSocket[] = [];
  class TestSocket {
    url: string;
    onopen: (() => void) | null = null;
    onclose: (() => void) | null = null;

    constructor(url: string) {
      this.url = url;
      sockets.push(this);
    }
    close() { this.onclose?.(); }
  }
  const worldSockets = () => sockets.filter(socket => socket.url.includes('/ws/career-world'));
  vi.stubGlobal('WebSocket', TestSocket);
  Object.entries({ token: 'test-token', worldId: 'career-world', wrestlerId: 'career-wrestler', playerType: 'wrestler' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/wrestler');
  render(<App />);
  await screen.findByText(new RegExp(before));
  // The dashboard and the checkpoints panel (for the world seed) each load the world once.
  const loads = getWorld.mock.calls.length;
  vi.useFakeTimers();
  act(() => worldSockets()[0].onopen?.());
  expect(screen.getByText('LIVE')).toBeDefined();
  expect(getWorld).toHaveBeenCalledTimes(loads);

  act(() => worldSockets()[0].close());
  expect(screen.getByText('OFFLINE')).toBeDefined();
  worldDate = after;
  act(() => vi.advanceTimersByTime(1000));
  expect(getWorld).toHaveBeenCalledTimes(loads);
  await act(async () => worldSockets()[1].onopen?.());

  expect(screen.getByText('LIVE')).toBeDefined();
  expect(screen.getByText(new RegExp(after))).toBeDefined();
});

it.each([
  {
    federation: 'summit-fed', titles: ['World Championship', 'TV Championship'], years: 7, contract: 'Active Contract',
    goals: [{ id: 1, goal_type: 'main_event_ppv', progress: 50 }],
  },
  { federation: null, titles: [], years: 0, contract: 'Free Agent', goals: [] },
])('renders career data from the wrestler response: $contract', async ({ federation, titles, years, contract, goals }) => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'career-user', username: 'career' },
      '/game/worlds/career-world': { current_game_date: '2026-01-01' },
      '/game/wrestlers/career-wrestler': {
        wrestler: { name: 'Alex Summit', experience_years: years, popularity: 68, morale: 76 },
        stats: null,
        current_federation: federation,
        current_championships: titles,
        win_loss: { wins: 14, losses: 6, draws: 1 },
      },
      '/game/wrestlers/career-wrestler/goals': goals,
    };
    return Response.json(responses[path] ?? []);
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'career-world', wrestlerId: 'career-wrestler', playerType: 'wrestler' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/wrestler');
  render(<App />);
  await screen.findByRole('heading', { name: 'Alex Summit' });
  fireEvent.click(screen.getByRole('tab', { name: /Career/ }));
  expect(screen.getByRole('heading', { name: 'Career Dossier' })).toBeDefined();
  expect(screen.getAllByText(contract).length).toBeGreaterThan(0);
  expect(screen.getByText('14-6-1')).toBeDefined();
  for (const title of titles) {
    expect(screen.getByText(title)).toBeDefined();
  }
  expect(screen.getByRole('heading', { name: 'Career goals' })).toBeDefined();
  if (goals.length) {
    expect(screen.getByText('Main event a PPV')).toBeDefined();
    expect(screen.getByText('50%')).toBeDefined();
  } else {
    expect(screen.getByText('No active career goals.')).toBeDefined();
  }
});

it('renders the two-column Career Hub dossier, schedule, and unified Promo Studio without a duplicate lower promo panel', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'career-user', username: 'career' },
      '/game/worlds/career-world': { current_game_date: '2026-04-12' },
      '/game/wrestlers/career-wrestler': {
        wrestler: { name: 'Marcus Vance', popularity: 68, morale: 76 },
        stats: null,
        current_federation: 'fed-1',
        current_championships: ['Ironclad Intercontinental Title'],
        win_loss: { wins: 14, losses: 6, draws: 1 },
      },
      '/game/worlds/career-world/wrestlers/career-wrestler/hub': {
        wrestler_id: 'career-wrestler',
        federation: { id: 'fed-1', name: 'Ironclad Pro Wrestling', short_name: 'IPW', prestige: 80 },
        contract: { id: 'c-1', status: 'active', salary_weekly: 4500, start_date: '2026-01-01', end_date: null, is_exclusive: true },
        championships: [{ id: 't-1', name: 'Ironclad Intercontinental Title', prestige: 78, defenses: 2 }],
        win_loss: { wins: 14, losses: 6, draws: 1 },
        active_storylines: [
          { id: 'sl-1', name: 'Blood Feud', storyline_type: 'feud', status: 'active', heat: 74, rivals: [{ id: 'g', name: 'Damian Graves' }] },
        ],
        upcoming_shows: [
          { id: 'sh-1', name: 'Friday Night Fury', show_type: 'weekly', game_date: '2026-04-17', is_booked: false, opponents: [] },
        ],
        recent_promos: [
          { id: 1, game_date: '2026-04-09', description: 'Marcus Vance cuts a promo (quality: 82, pop +4)' },
        ],
      },
      '/game/wrestlers/career-wrestler/goals': [],
    };
    return Response.json(responses[path] ?? []);
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'career-world', wrestlerId: 'career-wrestler', playerType: 'wrestler' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/wrestler');
  const { container } = render(<App />);
  await screen.findByRole('heading', { name: 'Marcus Vance' });

  // No duplicate standalone Promo battles panel in lower feed when on Stats tab
  expect(screen.queryByRole('region', { name: 'Promo battles' })).toBeNull();

  fireEvent.click(screen.getByRole('tab', { name: 'Career' }));
  expect(screen.getByText('Ironclad Pro Wrestling')).toBeDefined();
  expect(screen.getByText('Ironclad Intercontinental Title')).toBeDefined();
  expect(screen.getByText('Blood Feud vs Damian Graves')).toBeDefined();
  expect(screen.getByText('Heat 74/100')).toBeDefined();
  expect(screen.getByText('Friday Night Fury')).toBeDefined();
  expect(screen.getByRole('heading', { name: 'Promo Studio' })).toBeDefined();

  // Responsive two-column desktop grid collapsing below lg
  const hubGrid = container.querySelector('.grid.grid-cols-1.lg\\:grid-cols-12');
  expect(hubGrid).not.toBeNull();
});

it('shows an error when career data cannot be loaded', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => path === '/game/auth/me'
    ? Response.json({ id: 'career-user', username: 'career' })
    : Response.json({ detail: 'Career unavailable' }, { status: 500 })));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'career-world', wrestlerId: 'career-wrestler', playerType: 'wrestler' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/wrestler');
  render(<App />);
  expect(await screen.findByText('Career unavailable')).toBeDefined();
});

function deferredResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>(done => { resolve = done; });
  return { promise, resolve };
}

async function renderTrainingDashboard() {
  const action = deferredResponse();
  const tick = deferredResponse();
  const submitAction = vi.fn(() => action.promise);
  const advanceWorld = vi.fn(() => tick.promise);
  const getAction = vi.fn(() => Response.json({}, { status: 404 }));
  vi.stubGlobal('WebSocket', class { close() {} });
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/worlds/training-world/actions' && options?.method === 'POST') return submitAction();
    if (path === '/game/worlds/training-world/actions/training') return getAction();
    if (path === '/game/worlds/training-world/tick?days=1' && options?.method === 'POST') return advanceWorld();
    if (path === '/game/auth/me') return Response.json({ id: 'training-user', username: 'trainer' });
    if (path === '/game/wrestlers/training-wrestler') {
      return Response.json({ wrestler: { name: 'Alex Summit', condition: 90 }, stats: { stamina: 55 } });
    }
    return Response.json([]);
  }));
  Object.entries({ token: 'test-token', worldId: 'training-world', wrestlerId: 'training-wrestler', playerType: 'wrestler' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/wrestler');
  render(<App />);
  await screen.findByRole('heading', { name: 'Alex Summit' });
  fireEvent.click(screen.getByRole('tab', { name: 'Train' }));
  const train = screen.getByRole<HTMLButtonElement>('button', { name: 'Train!' });
  return { action, tick, submitAction, advanceWorld, getAction, train };
}

it('submits one training action and advances one day when Train is clicked twice while pending', async () => {
  const { action, tick, submitAction, advanceWorld, train } = await renderTrainingDashboard();
  act(() => {
    fireEvent.click(train);
    fireEvent.click(train);
  });
  expect(submitAction).toHaveBeenCalledTimes(1);
  expect(advanceWorld).not.toHaveBeenCalled();
  expect(train.disabled).toBe(true);
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Next Day' }).disabled).toBe(true);
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Next Week' }).disabled).toBe(true);

  await act(async () => action.resolve(Response.json({ status: 'pending' })));
  expect(advanceWorld).toHaveBeenCalledTimes(1);
  expect(train.disabled).toBe(true);
  await act(async () => tick.resolve(Response.json({ current_tick: 1 })));
  expect(train.disabled).toBe(false);
});

it('reenables Train without advancing the day when the training request fails', async () => {
  const { action, advanceWorld, train } = await renderTrainingDashboard();
  fireEvent.click(train);
  await act(async () => action.resolve(Response.json({ message: 'Could not train' }, { status: 500 })));
  expect(screen.getByText('Could not train')).toBeDefined();
  expect(advanceWorld).not.toHaveBeenCalled();
  expect(train.disabled).toBe(false);
  expect(trainingReceipt()?.textContent ?? '').toBe('');
});

it.each([
  { outcome: 'completed', status: 'completed', text: 'completed.' },
  { outcome: 'pending', status: 'pending', text: 'pending.' },
  { outcome: 'missing', errorCode: 404, text: 'queued; status could not be confirmed.' },
  { outcome: 'lookup error', errorCode: 500, text: 'queued; status could not be confirmed.' },
])('shows the training receipt when the result is $outcome', async ({ status, errorCode, text }) => {
  const { action, tick, getAction, train } = await renderTrainingDashboard();
  getAction.mockReturnValueOnce(errorCode
    ? Response.json({ message: 'Internal lookup error' }, { status: errorCode })
    : Response.json({ id: 'training', status }));
  fireEvent.click(train);
  await act(async () => action.resolve(Response.json({ id: 'training', status: 'pending' }, { status: 202 })));
  expect(trainingReceipt()?.textContent).toBe('Training stamina: pending.');
  expect(getAction).not.toHaveBeenCalled();
  await act(async () => tick.resolve(Response.json({ current_tick: 1 })));

  expect(getAction).toHaveBeenCalledTimes(1);
  expect(trainingReceipt()?.textContent).toBe(`Training stamina: ${text}`);
  expect(screen.queryByText(/Internal lookup error/)).toBeNull();
});

it.each([
  { firstStatus: 'pending', text: 'pending.' },
  { firstStatus: 'error', text: 'queued; status could not be confirmed.' },
])('rechecks a training receipt after $firstStatus on a later manual tick without retraining', async ({ firstStatus, text }) => {
  const { action, tick, advanceWorld, submitAction, getAction, train } = await renderTrainingDashboard();
  const failure = () => Response.json({ message: 'Internal lookup error' }, { status: 500 });
  getAction
    .mockReturnValueOnce(firstStatus === 'error' ? failure() : Response.json({ id: 'training', status: 'pending' }))
    .mockReturnValueOnce(Response.json({ id: 'training', status: 'completed' }));
  fireEvent.click(train);
  await act(async () => action.resolve(Response.json({ id: 'training', status: 'pending' }, { status: 202 })));
  await act(async () => tick.resolve(Response.json({ current_tick: 1 })));
  expect(trainingReceipt()?.textContent).toBe(`Training stamina: ${text}`);

  advanceWorld.mockResolvedValueOnce(Response.json({ current_tick: 2 }));
  await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Next Day' })));
  expect(trainingReceipt()?.textContent).toBe('Training stamina: completed.');
  expect(submitAction).toHaveBeenCalledTimes(1);
  expect(advanceWorld).toHaveBeenCalledTimes(2);
});

const llmReport = {
  world_id: 'refresh-world',
  settings: { mode: 'off', daily_budget_usd: null, overrides: {} },
  server_enabled: false,
  provider: { available: false, reason: 'disabled_on_server' },
  using_templates: true,
  today: {
    date: '2026-12-05', calls: 0, cost_usd: 0, by_feature: {},
    budget_usd: null, remaining_usd: null, budget_reached: false,
  },
  history: [],
};

async function renderRefreshDashboard() {
  const world = '/game/worlds/refresh-world';
  const wrestler = '/game/wrestlers/refresh-wrestler';
  const routes = [world, wrestler, `${world}/narrative?limit=20`, `${world}/federations`,
    `${wrestler}/stable`, `${wrestler}/manager`, `${wrestler}/goals`].sort();
  class Socket {
    static current: Socket;
    onopen?: () => void;
    onclose?: () => void;
    onmessage?: (event: { data: string }) => void;
    constructor(url: string) {
      if (url.includes('/ws/refresh-world')) Socket.current = this;
    }
    close() {}
  }
  vi.stubGlobal('WebSocket', Socket);
  const advance = deferredResponse();
  let worldResponse: Promise<Response> | undefined;
  let worldDate = '2026-01-01';
  let goalResponse = () => Response.json([{ id: 5, goal_type: 'prove_myself', progress: 30 }]);
  const fetchMock = vi.fn(async (path: string) => {
    if (path === `${world}/tick?days=7`) return advance.promise;
    if (path === world) return worldResponse ?? Response.json({ current_game_date: worldDate });
    if (path === wrestler) return Response.json({ wrestler: { name: 'Alex Summit' } });
    if (path === `${wrestler}/goals`) return goalResponse();
    if (path === `${world}/llm-usage`) return Response.json(llmReport);
    return Response.json([]);
  });
  vi.stubGlobal('fetch', fetchMock);
  Object.entries({ token: 'test-token', worldId: 'refresh-world', wrestlerId: 'refresh-wrestler', playerType: 'wrestler' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/wrestler');
  render(<App />);
  await screen.findByText(new RegExp(worldDate));
  fetchMock.mockClear();

  const emit = (type: string, tick?: number) =>
    Socket.current.onmessage?.({ data: JSON.stringify({ type, tick }) });
  return {
    advance,
    emit,
    reconnect: async () => {
      vi.useFakeTimers();
      try {
        Socket.current.onclose?.();
        await vi.advanceTimersByTimeAsync(1000);
        Socket.current.onopen?.();
      } finally {
        vi.useRealTimers();
      }
    },
    burst: (tick: number) => {
      emit('tick', tick);
      emit('show_completed');
      emit('show_completed');
    },
    blockRefresh: () => {
      const response = deferredResponse();
      worldResponse = response.promise;
      return (result = Response.json({ current_game_date: worldDate })) => {
        worldResponse = undefined;
        response.resolve(result);
      };
    },
    setWorldDate: (date: string) => { worldDate = date; },
    setGoalResponse: (response: typeof goalResponse) => { goalResponse = response; },
    expectRefreshes: (count: number) => expect(
      fetchMock.mock.calls.map(([path]) => path).filter(path => routes.includes(path)).sort(),
    ).toEqual(Array.from({ length: count }, () => routes).flat().sort()),
  };
}

it('refreshes career goal progress when the world ticks', async () => {
  const { burst, setGoalResponse } = await renderRefreshDashboard();
  fireEvent.click(screen.getByRole('tab', { name: 'Career' }));
  expect(screen.getByText('Prove myself')).toBeDefined();
  expect(screen.getByText('30%')).toBeDefined();

  setGoalResponse(() => Response.json([{ id: 5, goal_type: 'prove_myself', progress: 60 }]));
  await act(async () => burst(7));
  expect(screen.getByText('60%')).toBeDefined();
  expect(screen.queryByText('30%')).toBeNull();
});

it('keeps the career overview available and retries only goals if their request fails', async () => {
  const { burst, setGoalResponse } = await renderRefreshDashboard();
  fireEvent.click(screen.getByRole('tab', { name: 'Career' }));
  setGoalResponse(() => Response.json({}, { status: 500 }));
  await act(async () => burst(7));
  expect(screen.getByRole('heading', { name: 'Career Dossier' })).toBeDefined();
  expect(screen.getByRole('alert').textContent).toBe('Could not load career goals.');
  const fetchMock = vi.mocked(fetch);
  fetchMock.mockClear();

  setGoalResponse(() => Response.json([]));
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(await screen.findByText('No active career goals.')).toBeDefined();
  expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['/game/wrestlers/refresh-wrestler/goals']);
});

it.each(['before', 'after', 'without'] as const)(
  'refreshes once when Next Week returns %s socket tick and show frames',
  async (when) => {
    const { advance, burst, setWorldDate, expectRefreshes } = await renderRefreshDashboard();
    fireEvent.click(screen.getByRole('button', { name: 'Next Week' }));
    setWorldDate('2026-01-08');
    if (when === 'after') await act(async () => burst(7));
    expectRefreshes(0);
    await act(async () => advance.resolve(Response.json({ current_tick: 7 })));
    if (when === 'before') await act(async () => burst(7));
    expectRefreshes(1);
    expect(screen.getByText(/2026-01-08/)).toBeDefined();
    if (when !== 'without') expect(screen.getByText('3 events')).toBeDefined();
  },
);

it('refreshes once for an external tick and coalesces newer ticks during that load', async () => {
  const { blockRefresh, burst, emit, expectRefreshes } = await renderRefreshDashboard();
  const unblock = blockRefresh();
  await act(async () => burst(7));
  await act(async () => { burst(8); burst(9); });
  expectRefreshes(1);
  await act(async () => unblock());
  await act(async () => emit('show_completed'));
  expectRefreshes(2);
});

it.each([2, 7])('reloads after a non-increasing socket tick (%i)', async (tick) => {
  const { blockRefresh, burst, setWorldDate, expectRefreshes } = await renderRefreshDashboard();
  const unblock = blockRefresh();
  await act(async () => burst(7));
  await act(async () => burst(tick));
  expectRefreshes(1);
  setWorldDate('2026-01-03');
  await act(async () => unblock(Response.json({ current_game_date: '2026-01-08' })));
  expectRefreshes(2);
  expect(screen.getByText(/2026-01-03/)).toBeDefined();
});

it('retries an unsuccessful refresh on a later show frame for the same tick', async () => {
  const { blockRefresh, burst, emit, expectRefreshes } = await renderRefreshDashboard();
  const unblock = blockRefresh();
  await act(async () => burst(7));
  expectRefreshes(1);
  await act(async () => unblock(Response.json({ message: 'Could not load world' }, { status: 500 })));
  expect(screen.getByText('Could not load world')).toBeDefined();
  await act(async () => emit('show_completed'));
  expectRefreshes(2);
  await act(async () => emit('show_completed'));
  expectRefreshes(2);
});

it('refreshes a lower tick after a rollback while disconnected', async () => {
  const { burst, reconnect, setWorldDate, expectRefreshes } = await renderRefreshDashboard();
  await act(async () => burst(7));
  setWorldDate('2026-01-02');
  await act(reconnect);
  setWorldDate('2026-01-03');
  await act(async () => burst(2));
  expectRefreshes(3);
  expect(screen.getByText(/2026-01-03/)).toBeDefined();
});

it('refreshes deferred socket changes if the advance request fails', async () => {
  const { advance, burst, expectRefreshes } = await renderRefreshDashboard();
  fireEvent.click(screen.getByRole('button', { name: 'Next Week' }));
  await act(async () => burst(7));
  expectRefreshes(0);
  await act(async () => advance.resolve(Response.json({ message: 'Could not advance' }, { status: 500 })));
  expect(screen.getByText('Could not advance')).toBeDefined();
  expectRefreshes(1);
});

it('links to wrestler profile, record book, and opens DreamMatchDrawer from the header', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'career-user', username: 'career' },
      '/game/worlds/career-world': { current_game_date: '2026-01-01' },
      '/game/wrestlers/career-wrestler': { wrestler: { name: 'Alex Summit', condition: 90 }, stats: null },
      '/game/worlds/career-world/dream-matches': {
        formats: [{ key: 'singles', label: 'Singles', size: 2 }],
        sources: [],
        history: [],
      },
    };
    return Response.json(responses[path] ?? []);
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'career-world', wrestlerId: 'career-wrestler', playerType: 'wrestler' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/wrestler');
  render(<App />);

  expect((await screen.findByRole('link', { name: 'Profile' })).getAttribute('href')).toBe('/wrestlers/career-wrestler');
  expect(screen.getByRole('link', { name: 'Record Book' }).getAttribute('href')).toBe('/records');
  fireEvent.click(screen.getByRole('button', { name: 'Dream Match' }));
  expect(await screen.findByRole('dialog')).toBeDefined();
});
