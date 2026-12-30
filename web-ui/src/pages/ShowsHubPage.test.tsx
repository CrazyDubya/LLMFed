// @vitest-environment jsdom
import { act, cleanup, configure, fireEvent, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

// The first visit imports the route chunk before the screen can render.
configure({ asyncUtilTimeout: 4000 });

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

const calendarPath = '/worlds/world-1/ppv-calendar';
const ownedCalendarPath = '/worlds/world-1/federations/my-fed/ppv-calendar';
const announced = {
  id: 'world-summit', name: 'World Summit', federation_id: 'watch-fed', federation_name: 'Watch Federation',
  scheduled_date: '2026-02-15', theme: 'showcase',
  announced_matches: [{ wrestler_names: ['Ace Iron', 'Duke Storm'], match_type: 'singles', is_main_event: true }],
};

function renderCalendar(promoter: boolean) {
  const events = [announced];
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/auth/me') return Response.json({ id: 'booker' });
    if (path === '/scheduler/status') return Response.json({ running: false });
    if (path.endsWith('/federations')) return Response.json([
      { id: 'my-fed', name: 'My Federation' },
      { id: 'watch-fed', name: 'Watch Federation' },
    ]);
    if (path === calendarPath) return Response.json({ current_game_date: '2026-01-15', events });
    if (path === `${ownedCalendarPath}/new-ppv`) {
      if (options?.method === 'PATCH') {
        Object.assign(events[1], JSON.parse(options.body as string));
        return Response.json({ id: 'new-ppv' });
      }
      if (options?.method === 'DELETE') {
        events.pop();
        return new Response(null, { status: 204 });
      }
    }
    if (path === '/worlds/world-1/federations/my-fed/ppv-calendar') {
      const payload = JSON.parse(options?.body as string);
      events.push({ ...payload, id: 'new-ppv', federation_id: 'my-fed', federation_name: 'My Federation', announced_matches: [] });
      return Response.json({ id: 'new-ppv' }, { status: 201 });
    }
    if (path === '/worlds/world-1/federations/my-fed/ppv-calendar/new-ppv/show') {
      events.pop();
      return Response.json({ id: 'new-show' }, { status: 201 });
    }
    if (path === '/game/shows/new-show/card') return Response.json({
      show: { id: 'new-show', name: 'Winter Classic', show_type: 'ppv', game_date: '2026-02-14', federation_id: 'my-fed' },
      segments: [],
    });
    if (path === '/game/federations/my-fed/roster' || path === '/game/federations/my-fed/championships') {
      return Response.json([]);
    }
    return Response.json({ shows: [], counts: { all: 0, completed: 0, upcoming: 0 } });
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', 'world-1');
  if (promoter) {
    localStorage.setItem('playerType', 'promoter');
    localStorage.setItem('federationId', 'my-fed');
  }
  window.history.replaceState(null, '', '/shows');
  render(<App />);
  return fetchMock;
}

it('shows announced PPVs and their inked matchups to a spectator without promoter controls', async () => {
  renderCalendar(false);
  expect(await screen.findByRole('heading', { name: 'PPV Calendar' })).toBeDefined();
  expect(await screen.findByRole('heading', { name: announced.name })).toBeDefined();
  expect(screen.getByText('Ace Iron vs. Duke Storm')).toBeDefined();
  expect(screen.getByText(announced.scheduled_date)).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Plan a PPV' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Withdraw' })).toBeNull();
});

it('lets a promoter schedule a PPV for their own federation without advancing the world', async () => {
  const fetchMock = renderCalendar(true);
  const user = userEvent.setup();
  await user.click(await screen.findByRole('button', { name: 'Plan a PPV' }));
  await user.selectOptions(await screen.findByRole('combobox', { name: 'Promotion' }), 'Watch Federation');
  expect(screen.getByRole('heading', { name: announced.name })).toBeDefined();
  await user.type(screen.getByLabelText('PPV name'), 'Winter Classic');
  await user.type(screen.getByLabelText('Theme'), 'Showcase');
  fireEvent.change(screen.getByLabelText('PPV date'), { target: { value: '2026-01-15' } });
  const submit = screen.getByRole('button', { name: 'Announce PPV' }) as HTMLButtonElement;
  expect(submit.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('PPV date'), { target: { value: '2026-02-14' } });
  await user.click(submit);
  expect(await screen.findByRole('heading', { name: 'Winter Classic' })).toBeDefined();
  expect(fetchMock).toHaveBeenCalledWith('/worlds/world-1/federations/my-fed/ppv-calendar', expect.objectContaining({
    method: 'POST', body: JSON.stringify({ name: 'Winter Classic', theme: 'Showcase', scheduled_date: '2026-02-14' }),
  }));
  expect(fetchMock.mock.calls.filter(([, options]) => options?.method === 'POST')).toHaveLength(1);
  await user.click(screen.getByRole('button', { name: 'Build Card' }));
  await screen.findByRole('heading', { name: /Card Builder/ });
  expect(window.location.pathname).toBe('/show/new-show/book');
});

it('lets the promoter rename, reschedule and withdraw only their own unlinked upcoming announcement', async () => {
  const fetchMock = renderCalendar(true);
  const user = userEvent.setup();
  await screen.findByRole('heading', { name: announced.name });
  expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Withdraw' })).toBeNull();
  await user.click(screen.getByRole('button', { name: 'Plan a PPV' }));
  await user.type(screen.getByLabelText('PPV name'), 'Winter Classic');
  fireEvent.change(screen.getByLabelText('PPV date'), { target: { value: '2026-02-14' } });
  await user.click(screen.getByRole('button', { name: 'Announce PPV' }));
  await user.click(await screen.findByRole('button', { name: 'Edit' }));
  const name = screen.getByLabelText<HTMLInputElement>('PPV name');
  expect(name.value).toBe('Winter Classic');
  expect(screen.getByLabelText<HTMLInputElement>('PPV date').value).toBe('2026-02-14');
  await user.clear(name);
  await user.type(name, 'Spring Classic');
  fireEvent.change(screen.getByLabelText('PPV date'), { target: { value: '2026-01-15' } });
  const submit = screen.getByRole<HTMLButtonElement>('button', { name: 'Save changes' });
  expect(submit.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('PPV date'), { target: { value: '2026-03-14' } });
  await user.click(submit);
  await screen.findByRole('heading', { name: 'Spring Classic' });
  expect(screen.getByText('2026-03-14')).toBeDefined();
  expect(fetchMock).toHaveBeenCalledWith(`${ownedCalendarPath}/new-ppv`, expect.objectContaining({
    method: 'PATCH', body: JSON.stringify({ name: 'Spring Classic', scheduled_date: '2026-03-14' }),
  }));
  const confirm = vi.fn().mockReturnValueOnce(false).mockReturnValueOnce(true);
  vi.stubGlobal('confirm', confirm);
  await user.click(screen.getByRole('button', { name: 'Withdraw' }));
  expect(fetchMock.mock.calls.filter(([, options]) => options?.method === 'DELETE')).toHaveLength(0);
  await user.click(screen.getByRole('button', { name: 'Withdraw' }));
  await waitFor(() => expect(screen.queryByRole('heading', { name: 'Spring Classic' })).toBeNull());
  expect(screen.getByRole('heading', { name: announced.name })).toBeDefined();
  expect(fetchMock.mock.calls.filter(([, options]) => options?.method === 'DELETE')).toHaveLength(1);
});

it('labels a canceled show without displaying result stats', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/auth/me') return Response.json({ id: 'booker' });
    if (path === '/scheduler/status') return Response.json({ running: false });
    if (path.endsWith('/federations')) return Response.json([]);
    if (path === calendarPath) return Response.json({ current_game_date: '2026-01-15', events: [] });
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
      [calendarPath]: { current_game_date: '2026-01-15', events: [] },
      '/worlds/world-1/federations': [],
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

  await user.tab();
  expect(document.activeElement).toBe(screen.getByRole('link', { name: 'Skip to main content' }));
  await user.tab();
  expect(document.activeElement).toBe(screen.getByRole('link', { name: 'Record Book' }));
  expect(document.activeElement?.getAttribute('href')).toBe('/records');
  await user.tab();
  expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Dream Match' }));
  await user.tab();
  expect(document.activeElement).toBe(screen.getByRole('link', { name: 'Back to your worlds' }));
  for (const name of [/All/, /Completed/, /Upcoming/]) {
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
    if (url.pathname.endsWith('/ppv-calendar')) return Response.json({ current_game_date: '2026-01-15', events: [] });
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

it('lets the promoter reopen a linked far-future PPV without exposing edits on other cards', async () => {
  const upcoming = { show_type: 'ppv', game_date: '2027-01-01', is_completed: false, is_canceled: false };
  const shows = [
    { ...upcoming, id: 'far-future', name: 'Far Future PPV', federation_id: 'my-fed' },
    { ...upcoming, id: 'rival', name: 'Rival PPV', federation_id: 'watch-fed' },
    { ...upcoming, id: 'canceled', name: 'Canceled PPV', federation_id: 'my-fed', is_canceled: true },
    { ...upcoming, id: 'completed', name: 'Completed PPV', federation_id: 'my-fed', is_completed: true },
  ];
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/auth/me') return Response.json({ id: 'booker' });
    if (path === '/scheduler/status') return Response.json({ running: false });
    if (path.endsWith('/federations')) return Response.json([]);
    if (path === calendarPath) return Response.json({ current_game_date: '2026-01-15', events: [] });
    return Response.json({ shows, counts: { all: 4, completed: 1, upcoming: 2 } });
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', 'world-1');
  localStorage.setItem('playerType', 'promoter');
  localStorage.setItem('federationId', 'my-fed');
  window.history.replaceState(null, '', '/shows');
  render(<App />);

  expect((await screen.findByRole('link', { name: /PPV Far Future PPV/ })).getAttribute('href')).toBe('/show/far-future');
  expect((screen.getByRole('link', { name: 'Edit card: Far Future PPV' })).getAttribute('href')).toBe('/show/far-future/book');
  expect(screen.queryByRole('button', { name: 'Edit' })).toBeNull();
  expect(screen.queryByRole('button', { name: 'Withdraw' })).toBeNull();
  expect(screen.getAllByRole('link', { name: /Edit card:/ })).toHaveLength(1);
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
    if (path === `/worlds/${worldId}/ppv-calendar`) return Response.json({ current_game_date: '2026-01-15', events: [] });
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

it('opens on a promoter\'s own shows, flags an empty card and goes back to their Shows screen', async () => {
  const mine = { id: 'my-show', name: 'Summit Live', show_type: 'weekly', is_completed: false, is_canceled: false,
    game_date: '2026-01-18', federation_id: 'my-fed', federation_name: 'Summit', booked_segments: 0 };
  const theirs = { id: 'their-show', name: 'Rival Rumble', show_type: 'ppv', is_completed: false, is_canceled: false,
    game_date: '2026-01-17', federation_id: 'rival-fed', federation_name: 'Rival', booked_segments: 0 };
  const fetchMock = vi.fn(async (path: string) => {
    const query = new URL(path, 'http://x').searchParams;
    if (path.startsWith('/worlds/world-1/shows?')) {
      const shows = query.get('federation_id') === 'my-fed' ? [mine] : [theirs, mine];
      return Response.json({ shows, counts: { all: shows.length, completed: 0, upcoming: shows.length } });
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'booker', username: 'booker' },
      [calendarPath]: { current_game_date: '2026-01-15', events: [] },
      '/worlds/world-1/federations': [{ id: 'my-fed', name: 'Summit' }, { id: 'rival-fed', name: 'Rival' }],
      '/scheduler/status': { running: false },
    };
    return Response.json(responses[path] ?? []);
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'world-1', federationId: 'my-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/shows');
  const user = userEvent.setup();
  render(<App />);

  expect(await screen.findByRole('link', { name: /Summit Live.*EMPTY CARD/ })).toBeDefined();
  expect(screen.queryByText('Rival Rumble')).toBeNull();
  expect(screen.getByRole('link', { name: 'Build card: Summit Live' }).getAttribute('href')).toBe('/show/my-show/book');
  expect(screen.getByRole('link', { name: 'Back to your shows' }).getAttribute('href')).toBe('/promoter/shows');

  const [promotion] = screen.getAllByRole('combobox', { name: 'Promotion' });
  await user.selectOptions(promotion, '');
  expect(await screen.findByRole('link', { name: /Rival Rumble.*NO MATCHES YET/ })).toBeDefined();
  expect(screen.queryByRole('link', { name: 'Build card: Rival Rumble' })).toBeNull();
});

it('opens DreamMatchDrawer from the Shows Hub header', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/auth/me') return Response.json({ id: 'booker', username: 'booker' });
    if (path === calendarPath) return Response.json({ current_game_date: '2026-01-15', events: [] });
    if (path.endsWith('/federations')) return Response.json([]);
    if (path === '/scheduler/status') return Response.json({ running: false });
    if (path === '/game/worlds/world-1/dream-matches') {
      return Response.json({ formats: [{ key: 'singles', label: 'Singles', size: 2 }], sources: [], history: [] });
    }
    return Response.json({ shows: [], counts: { all: 0, completed: 0, upcoming: 0 } });
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', 'world-1');
  window.history.replaceState(null, '', '/shows');
  render(<App />);

  fireEvent.click(await screen.findByRole('button', { name: 'Dream Match' }));
  expect(await screen.findByRole('dialog')).toBeDefined();
});

it('renders full-opacity filter count badges and keyboard-focusable scroll containers', async () => {
  renderCalendar(false);
  expect(await screen.findByRole('heading', { name: announced.name })).toBeDefined();

  for (const label of ['All (0)', 'Completed (0)', 'Upcoming (0)']) {
    const button = screen.getByRole('button', { name: label });
    const badge = button.querySelector('span');
    expect(badge).not.toBeNull();
    expect(badge?.textContent).toBe('(0)');
    expect(badge?.className).not.toContain('opacity-70');
  }

  const ppvList = screen.getByRole('list', { name: 'Upcoming pay-per-views' });
  expect(ppvList.tagName).toBe('OL');
  expect(ppvList.getAttribute('tabindex')).toBe('0');

  const liveFeedRegion = screen.getByRole('log', { name: 'Live feed events' });
  expect(liveFeedRegion.getAttribute('tabindex')).toBe('0');
});
