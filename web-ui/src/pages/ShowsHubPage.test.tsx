// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

it('labels a canceled show without displaying result stats', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/auth/me') return Response.json({ id: 'booker' });
    if (path === '/scheduler/status') return Response.json({ running: false });
    if (path.endsWith('/federations')) return Response.json([]);
    return Response.json({
      shows: [{ id: 'empty-card', name: 'Empty Card', show_type: 'weekly', is_completed: false,
        is_canceled: true, attendance: 0, gate_revenue: 0 }],
      counts: { all: 1, completed: 0, upcoming: 0 },
    });
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', 'world-1');
  window.history.replaceState(null, '', '/shows');
  render(<App />);

  const card = await screen.findByRole('link', { name: /Empty Card.*CANCELED/ });
  expect(card.textContent).not.toMatch(/COMPLETED|attendance|gate/);
  expect(screen.getByRole('button', { name: 'Upcoming (0)' })).toBeDefined();
});

it('tabs to completed and upcoming show cards and opens the focused show with Enter', async () => {
  const completed = { id: 'summit-showdown', name: 'Summit Showdown', show_type: 'ppv', is_completed: true };
  const upcoming = { id: 'friday-night-live', name: 'Friday Night Live', show_type: 'weekly', is_completed: false };
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'booker', username: 'booker' },
      '/worlds/world-1/shows?status=all&limit=25&offset=0&include_counts=true': {
        shows: [completed, upcoming],
        counts: { all: 2, completed: 1, upcoming: 1 },
      },
      '/scheduler/status': { running: false },
      '/game/shows/friday-night-live/card': { show: upcoming, segments: [] },
    };
    return Response.json(responses[path] ?? []);
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', 'world-1');
  window.history.replaceState(null, '', '/shows');
  const user = userEvent.setup();

  render(<App />);
  await screen.findByRole('heading', { name: completed.name });

  for (const name of ['Back', /All/, /Completed/, /Upcoming/]) {
    await user.tab();
    expect(document.activeElement).toBe(screen.getByRole('button', { name }));
  }
  await user.tab();
  expect(document.activeElement).toBe(screen.getByRole('combobox', { name: 'Promotion' }));
  await user.tab();
  expect(document.activeElement?.textContent).toContain(completed.name);
  expect(document.activeElement).toBe(screen.getByRole('link', { name: /Summit Showdown/ }));

  await user.tab();
  expect(document.activeElement).toBe(screen.getByRole('link', { name: /Friday Night Live/ }));
  await user.keyboard('{Enter}');

  await screen.findByRole('heading', { level: 1, name: upcoming.name });
  expect(window.location.pathname).toBe('/show/friday-night-live');
});

it('shows world-wide counts and reaches the last completed show', async () => {
  const shows = Array.from({ length: 205 }, (_, index) => ({
    id: String(205 - index),
    name: `Show ${205 - index}`,
    show_type: 'weekly',
    is_completed: index >= 101,
  }));
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const url = new URL(path, window.location.origin);
    if (url.pathname === '/game/auth/me') return Response.json({ id: 'shows-user' });
    if (url.pathname === '/scheduler/status') return Response.json({ running: false });
    if (url.pathname.endsWith('/federations')) return Response.json([]);
    const limit = Number(url.searchParams.get('limit'));
    const offset = Number(url.searchParams.get('offset'));
    const status = url.searchParams.get('status');
    const filtered = shows.filter(show => status === 'completed' ? show.is_completed
      : status === 'upcoming' ? !show.is_completed : true);
    const page = filtered.slice(offset, offset + limit);
    return Response.json(url.searchParams.has('include_counts')
      ? { shows: page, counts: { all: 205, completed: 104, upcoming: 101 } }
      : page);
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'shows-test-token');
  localStorage.setItem('worldId', 'shows-test-world');
  window.history.replaceState(null, '', '/shows');
  render(<App />);

  expect(await screen.findByRole('button', { name: 'All (205)' })).toBeDefined();
  expect(screen.getByRole('button', { name: 'Upcoming (101)' })).toBeDefined();
  expect(screen.getByRole('heading', { name: 'Show 205' })).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Completed (104)' }));
  expect(await screen.findByRole('heading', { name: 'Show 104' })).toBeDefined();
  for (const first of [79, 54, 29, 4]) {
    fireEvent.click(screen.getByRole('button', { name: 'Next' }));
    expect(await screen.findByRole('heading', { name: `Show ${first}` })).toBeDefined();
  }
  expect(screen.getByRole('heading', { name: 'Show 1' })).toBeDefined();
  expect((screen.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Upcoming (101)' }));
  expect(await screen.findByRole('heading', { name: 'Show 205' })).toBeDefined();
});

it('filters by promotion, resets pagination, and updates all tab counts', async () => {
  const requests: Array<[string | null, string | null]> = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const url = new URL(path, window.location.origin);
    if (url.pathname === '/game/auth/me') return Response.json({ id: 'spectator' });
    if (url.pathname === '/scheduler/status') return Response.json({ running: false });
    if (url.pathname === '/game/worlds/shows-promotion-world/federations') {
      return Response.json([{ id: 'summit', name: 'Summit Wrestling' }, { id: 'rival', name: 'Rival Wrestling' }]);
    }
    const promotion = url.searchParams.get('federation_id');
    const offset = url.searchParams.get('offset');
    requests.push([promotion, offset]);
    return Response.json({
      shows: [{ id: 'test-show', name: promotion === 'summit' ? 'Summit Show' : `World Show ${offset}`, show_type: 'weekly' }],
      counts: promotion === 'summit' ? { all: 30, completed: 12, upcoming: 17 } : { all: 70, completed: 35, upcoming: 34 },
    });
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'shows-test-token');
  localStorage.setItem('worldId', 'shows-promotion-world');
  window.history.replaceState(null, '', '/shows');
  const user = userEvent.setup();
  render(<App />);

  await screen.findByRole('heading', { name: 'World Show 0' });
  const selector = screen.getByRole<HTMLSelectElement>('combobox', { name: 'Promotion' });
  expect(selector.selectedOptions[0].textContent).toBe('All promotions');
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  await screen.findByRole('heading', { name: 'World Show 25' });
  expect(screen.getByText('Page 2 of 3')).toBeDefined();

  await user.selectOptions(selector, 'Summit Wrestling');
  await screen.findByRole('heading', { name: 'Summit Show' });
  expect(requests).toEqual([[null, '0'], [null, '25'], ['summit', '0']]);
  expect(screen.getByText('Page 1 of 2')).toBeDefined();
  expect(screen.getByRole('button', { name: 'All (30)' })).toBeDefined();
  expect(screen.getByRole('button', { name: 'Completed (12)' })).toBeDefined();
  expect(screen.getByRole('button', { name: 'Upcoming (17)' })).toBeDefined();
});

it('retries the requested page after a Next request fails', async () => {
  let nextRequests = 0;
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const url = new URL(path, window.location.origin);
    if (url.pathname === '/game/auth/me') return Response.json({ id: 'shows-user' });
    if (url.pathname === '/scheduler/status') return Response.json({ running: false });
    if (url.pathname.endsWith('/federations')) return Response.json([]);
    const offset = Number(url.searchParams.get('offset'));
    if (offset === 25 && ++nextRequests === 1) {
      return Response.json({ message: 'Temporarily unavailable' }, { status: 503 });
    }
    return Response.json({
      shows: [{ id: String(offset), name: `Show at offset ${offset}`, show_type: 'weekly' }],
      counts: { all: 26, completed: 0, upcoming: 26 },
    });
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'shows-test-token');
  localStorage.setItem('worldId', 'shows-retry-world');
  window.history.replaceState(null, '', '/shows');
  render(<App />);

  expect(await screen.findByRole('heading', { name: 'Show at offset 0' })).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Next' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Temporarily unavailable');
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  expect(await screen.findByRole('heading', { name: 'Show at offset 25' })).toBeDefined();
  expect(screen.getByText('Page 2 of 2')).toBeDefined();
  expect(screen.queryByRole('alert')).toBeNull();
  expect(nextRequests).toBe(2);
});

async function renderLiveShows(worldId: string) {
  let publish!: (event: { type: string; tick?: number }) => void;
  const pending: Array<(response: Response) => void> = [];
  const loadShows = vi.fn(() => new Promise<Response>(resolve => pending.push(resolve)));
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/auth/me') return Response.json({ id: 'shows-user' });
    if (path === '/scheduler/status') return Response.json({ running: false });
    if (path.endsWith('/federations')) return Response.json([]);
    return loadShows();
  }));
  vi.stubGlobal('WebSocket', class {
    onmessage?: (event: { data: string }) => void;
    constructor() {
      publish = event => this.onmessage?.({ data: JSON.stringify(event) });
    }
    close() {}
  });
  localStorage.setItem('token', 'shows-test-token');
  localStorage.setItem('worldId', worldId);
  window.history.replaceState(null, '', '/shows');
  render(<App />);

  const finish = async (index: number, name?: string) => {
    await act(async () => pending[index](name ? Response.json({
      shows: [{ id: 'test-show', name, show_type: 'weekly' }],
      counts: { all: 1, completed: 0, upcoming: 1 },
    }) : Response.json({ message: 'Temporarily unavailable' }, { status: 503 })));
    if (name) await screen.findByRole('heading', { name });
  };
  await vi.waitFor(() => expect(loadShows).toHaveBeenCalledTimes(1));
  await finish(0, 'Initial Show');
  return { loadShows, finish, publish };
}

it('refreshes once per tick burst, including after a same-tick snapshot rollback', async () => {
  const { loadShows, finish, publish } = await renderLiveShows('shows-burst-world');
  await act(async () => {
    publish({ type: 'tick', tick: 7 });
    publish({ type: 'show_completed' });
    publish({ type: 'show_completed' });
  });
  expect(loadShows).toHaveBeenCalledTimes(2);
  await finish(1, 'Updated Show');
  await act(async () => publish({ type: 'show_completed' }));
  expect(loadShows).toHaveBeenCalledTimes(2);

  await act(async () => {
    publish({ type: 'tick', tick: 7 });
    publish({ type: 'show_completed' });
  });
  expect(loadShows).toHaveBeenCalledTimes(3);
  await finish(2, 'Restored Show');
});

it('uses a completion received in flight to recover from a failed tick refresh', async () => {
  const { loadShows, finish, publish } = await renderLiveShows('shows-failure-world');
  await act(async () => publish({ type: 'tick', tick: 7 }));
  await act(async () => publish({ type: 'show_completed' }));
  expect(loadShows).toHaveBeenCalledTimes(2);
  await finish(1);
  await vi.waitFor(() => expect(loadShows).toHaveBeenCalledTimes(3));
  expect(screen.getByRole('heading', { name: 'Initial Show' })).toBeDefined();
  await finish(2, 'Recovered Show');
  await act(async () => publish({ type: 'show_completed' }));
  expect(loadShows).toHaveBeenCalledTimes(3);
});

it('refreshes for a completion without a preceding usable tick', async () => {
  const { loadShows, finish, publish } = await renderLiveShows('shows-unticked-world');
  await act(async () => publish({ type: 'show_completed' }));
  expect(loadShows).toHaveBeenCalledTimes(2);
  await finish(1, 'Completed Show');
});

it('sends a signed-in user without an active world to the saved-game Continue', async () => {
  const fetchMock = vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'booker', username: 'booker' },
      '/worlds/saved-world/my-player': { id: 'player-1', world_id: 'saved-world', player_type: 'promoter' },
    };
    return Response.json(responses[path] ?? []);
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('savedWorldId:booker', 'saved-world');
  window.history.replaceState(null, '', '/shows');

  render(<App />);

  expect(await screen.findByRole('button', { name: 'Continue' })).toBeDefined();
  expect(window.location.pathname).toBe('/setup');
  expect(fetchMock.mock.calls.some(([path]) => String(path).includes('/shows'))).toBe(false);
});
