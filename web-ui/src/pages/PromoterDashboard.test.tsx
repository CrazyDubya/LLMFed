// @vitest-environment jsdom
import { act, cleanup, configure, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

// The first visit imports the route chunk before the screen can render.
configure({ asyncUtilTimeout: 4000 });

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

it('lets promoter header controls wrap and keeps the budget with the buttons on desktop', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'header-user', username: 'promoter' },
      '/game/federations/header-fed': { name: 'Summit Wrestling', budget: 50000 },
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'header-world', federationId: 'header-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);

  const header = within(await screen.findByRole('banner', {}, { timeout: 5000 }));
  const title = await header.findByRole('heading', { name: 'Summit Wrestling' });
  const budget = header.getByText(/^Budget:/);
  const controls = budget.parentElement!;
  expect(title.parentElement!.parentElement).toBe(controls.parentElement);
  expect(controls.parentElement!.classList.contains('flex-wrap')).toBe(true);
  expect(controls.classList.contains('flex-wrap')).toBe(true);
  expect(budget.classList.contains('basis-full')).toBe(true);
  expect(budget.classList.contains('sm:basis-auto')).toBe(true);
  expect(within(controls).getAllByRole('button').map(button => button.getAttribute('aria-label') ?? button.textContent)).toEqual([
    'Next Day', 'Next Week', 'To next PPV', 'Alerts', 'Exit',
  ]);
});

const audiencePath = '/game/worlds/audience-world/federations/audience-fed/audience';
const audiencePayload = {
  current: {
    total_population: 1000,
    total_merch_revenue: 123.45,
    segments: {
      casual: { population: 400, satisfaction: 52.5 },
      hardcore: { population: 200, satisfaction: 62 },
      family: { population: 200, satisfaction: 48 },
      smark: { population: 150, satisfaction: 55 },
      lapsed: { population: 50, satisfaction: 34 },
    },
  },
  shows: [
    {
      id: 'new',
      name: 'New Show',
      game_date: '2026-01-02',
      audience_impact: {
        merch_revenue: 42,
        segments: { casual: { population_delta: -10, satisfaction_delta: 1.5 } },
      },
    },
    { id: 'old', name: 'Old Show', game_date: '2026-01-01', audience_impact: null },
  ],
  next_cursor: null,
};

function renderAudience(loadAudience: (cursor: string | null) => Response | Promise<Response>) {
  const fetchMock = vi.fn(async (path: string) => {
    if (path === audiencePath || path.startsWith(`${audiencePath}?`)) {
      return loadAudience(new URL(path, 'http://localhost').searchParams.get('cursor'));
    }
    if (path === '/game/auth/me') return Response.json({ id: 'audience-user', username: 'promoter' });
    if (path === '/game/federations/audience-fed') return Response.json({ name: 'Summit Wrestling' });
    if (path === '/game/worlds/audience-world/tick?days=1') return Response.json({ current_tick: 1 });
    return Response.json([]);
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'audience-world', federationId: 'audience-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  return fetchMock;
}

it('shows the current fan mix, segment satisfaction, merch and recorded show changes', async () => {
  renderAudience(() => Response.json(audiencePayload));
  const panel = within(await screen.findByRole('region', { name: 'Audience' }));
  const mix = within(await panel.findByRole('list', { name: 'Current fan mix' }));
  expect(mix.getAllByRole('heading').map(heading => heading.textContent)).toEqual([
    'Casual', 'Hardcore', 'Family', 'Smark', 'Lapsed',
  ]);
  expect(mix.getByText('400 fans')).toBeTruthy();
  expect(mix.getByText('40%')).toBeTruthy();
  expect(mix.getByText('Satisfaction: 52.5/100')).toBeTruthy();
  expect(panel.getByText('$123.45')).toBeTruthy();
  expect(panel.getByText('New Show')).toBeTruthy();
  expect(panel.getByText('$42.00 merch')).toBeTruthy();
  expect(panel.getByRole('cell', { name: '-10' })).toBeTruthy();
  expect(panel.getByRole('cell', { name: '+1.5 pts' })).toBeTruthy();
  expect(panel.getByText('Old Show')).toBeTruthy();
  expect(panel.getByText('Audience change not recorded')).toBeTruthy();
});

it('explains missing legacy audience data without displaying zero fans or sales', async () => {
  renderAudience(() => Response.json({ current: null, shows: [audiencePayload.shows[1]] }));
  const panel = within(await screen.findByRole('region', { name: 'Audience' }));
  expect(await panel.findByText('No audience data has been recorded for this promotion.')).toBeTruthy();
  expect(panel.getByText('Audience change not recorded')).toBeTruthy();
  expect(panel.queryByText('Total fans')).toBeNull();
  expect(panel.queryByText('Lifetime merch sales')).toBeNull();
});

async function waitForAudienceDashboardReady(fetchMock: ReturnType<typeof renderAudience>) {
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  await vi.waitFor(() => {
    expect(fetchMock).toHaveBeenCalledWith('/game/worlds/audience-world/booker', expect.any(Object));
    expect(fetchMock).toHaveBeenCalledWith('/game/federations/audience-fed/intents', expect.any(Object));
  });
}

it('keeps the dashboard usable when the audience request fails and retries only that request', async () => {
  const load = vi.fn(() => Response.json(audiencePayload))
    .mockImplementationOnce(() => Response.json({ message: 'Unavailable' }, { status: 503 }));
  const fetchMock = renderAudience(load);
  await waitForAudienceDashboardReady(fetchMock);
  const panel = within(screen.getByRole('region', { name: 'Audience' }));
  const error = within(await panel.findByRole('alert'));
  fetchMock.mockClear();
  fireEvent.click(error.getByRole('button', { name: 'Retry' }));
  expect(await panel.findByText('$123.45')).toBeTruthy();
  expect(panel.queryByRole('alert')).toBeNull();
  expect(fetchMock.mock.calls).toEqual([[audiencePath, expect.any(Object)]]);
});

it('loads older audience shows on demand and retries a failed page without replacing totals or rows', async () => {
  const pending = deferredResponse();
  const older = vi.fn<() => Response | Promise<Response>>(() => Response.json({
    current: null,
    shows: [{ ...audiencePayload.shows[1], id: 'earliest', name: 'Earliest Show' }],
    next_cursor: null,
  })).mockImplementationOnce(() => pending.promise);
  const cursor = 'old+page';
  const fetchMock = renderAudience(value => value === cursor
    ? older()
    : Response.json({ ...audiencePayload, next_cursor: cursor }));
  await waitForAudienceDashboardReady(fetchMock);
  const panel = within(await screen.findByRole('region', { name: 'Audience' }));
  const more = await panel.findByRole('button', { name: 'Load older shows' }) as HTMLButtonElement;
  expect(older).not.toHaveBeenCalled();
  expect(panel.queryByText('Earliest Show')).toBeNull();

  fetchMock.mockClear();
  fireEvent.click(more);
  expect(more.disabled).toBe(true);
  expect(more.textContent).toBe('Loading older shows…');
  fireEvent.click(more);
  await act(async () => pending.resolve(new Response(null, { status: 503 })));
  expect((await panel.findByRole('alert')).textContent).toBe('Could not load older shows.');
  expect(panel.getByText('Old Show')).toBeTruthy();
  expect(panel.getByText('$123.45')).toBeTruthy();

  fireEvent.click(panel.getByRole('button', { name: 'Retry loading older shows' }));
  expect(await panel.findByText('Earliest Show')).toBeTruthy();
  expect(panel.getAllByText(/^(New|Old|Earliest) Show$/).map(row => row.textContent))
    .toEqual(['New Show', 'Old Show', 'Earliest Show']);
  expect(panel.getByText('$123.45')).toBeTruthy();
  expect(panel.queryByRole('alert')).toBeNull();
  expect(panel.queryByRole('button', { name: 'Load older shows' })).toBeNull();
  expect(fetchMock.mock.calls.map(([path]) => path)).toEqual([
    `${audiencePath}?cursor=old%2Bpage`, `${audiencePath}?cursor=old%2Bpage`,
  ]);
});

it('keeps already loaded older audience shows on Next Day', async () => {
  const olderShow = { ...audiencePayload.shows[1], id: 'earliest', name: 'Earliest Show' };
  const load = vi.fn((cursor: string | null) => Response.json(cursor
    ? { ...audiencePayload, shows: [olderShow], next_cursor: null }
    : { ...audiencePayload, next_cursor: 'old' }));
  renderAudience(load);
  const panel = within(await screen.findByRole('region', { name: 'Audience' }));
  fireEvent.click(await panel.findByRole('button', { name: 'Load older shows' }));
  expect(await panel.findByText('Earliest Show')).toBeTruthy();

  load.mockClear();
  load.mockReturnValueOnce(Response.json({
    ...audiencePayload,
    next_cursor: 'new',
    shows: [{ ...audiencePayload.shows[0], id: 'latest', name: 'Latest Show' }, audiencePayload.shows[0]],
  }));
  fireEvent.click(screen.getByRole('button', { name: 'Next Day' }));
  expect(await panel.findByText('Latest Show')).toBeTruthy();
  expect(panel.getAllByText(/^(Latest|New|Old|Earliest) Show$/).map(row => row.textContent))
    .toEqual(['Latest Show', 'New Show', 'Old Show', 'Earliest Show']);
  expect(panel.queryByRole('button', { name: 'Load older shows' })).toBeNull();
  expect(load.mock.calls).toEqual([[null]]);
});

it('keeps all roster columns in a horizontally scrollable region', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'roster-user', username: 'promoter' },
      '/game/federations/roster-fed': { name: 'Summit Wrestling' },
      '/game/federations/roster-fed/roster': [
        { id: 'ivy', name: 'Ivy Steele', alignment: 'face', popularity: 74, condition: 93, is_injured: false },
      ],
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'roster-world', federationId: 'roster-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  fireEvent.click(await screen.findByRole('link', { name: 'Roster (1)' }));

  const region = screen.getByRole('region', { name: 'Roster' });
  expect(region.classList.contains('overflow-x-auto')).toBe(true);
  const table = within(region).getByRole('table', { name: 'Roster' });
  const colHeaders = within(table).getAllByRole('columnheader');
  expect(colHeaders.map(header => header.textContent)).toEqual([
    'Name', 'Alignment', 'Faction', 'Manager', 'Popularity', 'Condition', 'Status',
  ]);
  expect(colHeaders.every(header => header.getAttribute('scope') === 'col')).toBe(true);
  const rowHeader = within(table).getByRole('rowheader', { name: 'Ivy Steele' });
  expect(rowHeader.getAttribute('scope')).toBe('row');
});

it.each([
  { budget: -17181.2, text: `Budget: -$${(17181).toLocaleString()}`, color: 'text-red-400' },
  { budget: -0.5, text: `Budget: -$${(1).toLocaleString()}`, color: 'text-red-400' },
  { budget: -0.4, text: `Budget: $${(0).toLocaleString()}`, color: 'text-green-400' },
  { budget: 17181.2, text: `Budget: $${(17181).toLocaleString()}`, color: 'text-green-400' },
  { budget: 0, text: `Budget: $${(0).toLocaleString()}`, color: 'text-green-400' },
])('renders the budget with the expected sign and color: $budget', async ({ budget, text, color }) => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'budget-user', username: 'promoter' },
      '/game/worlds/budget-world': { current_game_date: '2026-01-01' },
      '/game/federations/budget-fed': { name: 'Summit Wrestling', budget },
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'budget-world', federationId: 'budget-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  expect(screen.getByText(text).classList.contains(color)).toBe(true);
});

it('shows the reigning champion and distinguishes vacant titles', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'titles-user', username: 'promoter' },
      '/game/worlds/titles-world': { current_game_date: '2026-01-01' },
      '/game/federations/titles-fed': { name: 'Summit Wrestling' },
      '/game/federations/titles-fed/roster': [{ id: 'ivy', name: 'Ivy Steel' }],
      '/game/federations/titles-fed/championships': [
        { id: 'world', name: 'World Championship', current_holder_id: 'ivy', prestige: 50, defenses: 3 },
        { id: 'tv', name: 'Television Championship', current_holder_id: null, prestige: 35, defenses: 0 },
        { id: 'openweight', name: 'Openweight Championship', current_holder_id: 'nova', holder_name: 'Nova Reyes', prestige: 40, defenses: 1 },
        { id: 'national', name: 'National Championship', current_holder_id: 'missing', prestige: 45, defenses: 2 },
      ],
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'titles-world', federationId: 'titles-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fireEvent.click(screen.getByRole('link', { name: 'Titles' }));

  await screen.findByRole("cell", { name: "World Championship" });
  const row = (name: string) => within(screen.getByRole('cell', { name }).closest('tr')!);
  expect(row('World Championship').getByText('Ivy Steel')).toBeDefined();
  expect(row('World Championship').getByText('50')).toBeDefined();
  expect(row('World Championship').getByText('3')).toBeDefined();
  expect(row('Television Championship').getByText('Vacant')).toBeDefined();
  expect(row('Openweight Championship').getByText('Nova Reyes')).toBeDefined();
  expect(row('National Championship').getByText('Unknown')).toBeDefined();
  expect(screen.getAllByText('Vacant')).toHaveLength(1);
});

it('loads reign history in the inspection drawer for the selected title', async () => {
  const historyPath = (id: string) => `/game/championships/${id}/history`;
  let tvHistoryFails = true;
  let worldChampion = { current_holder_id: 'nova', defenses: 1 };
  const fetchMock = vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'history-user', username: 'promoter' },
      '/game/worlds/history-world': { current_game_date: '2026-01-22' },
      '/game/federations/history-fed': { name: 'Summit Wrestling' },
      '/game/federations/history-fed/roster': [{ id: 'nova', name: 'Nova Reyes' }],
      '/game/federations/history-fed/championships': [
        { id: 'world', name: 'World Championship', prestige: 50, ...worldChampion },
        { id: 'tv', name: 'Television Championship', current_holder_id: null, prestige: 35, defenses: 0 },
      ],
      [historyPath('world')]: [
        { id: 2, wrestler_id: 'nova', wrestler_name: 'Nova Reyes', reign_start: '2026-01-15', reign_end: null, defenses: 1 },
        { id: 1, wrestler_id: 'ivy', wrestler_name: 'Ivy Steel', reign_start: '2026-01-01', reign_end: '2026-01-15', defenses: 2 },
      ],
    };
    if (path === historyPath('tv') && tvHistoryFails) {
      return Response.json({ message: 'History unavailable' }, { status: 500 });
    }
    if (path.endsWith('/audience')) return Response.json({ current: null, shows: [] });
    return Response.json(responses[path] ?? []);
  });
  vi.stubGlobal('fetch', fetchMock);
  class Socket {
    static current: Socket;
    onmessage?: (event: { data: string }) => void;
    constructor(url: string) {
      if (url.includes('/ws/history-world')) Socket.current = this;
    }
    close() {}
  }
  vi.stubGlobal('WebSocket', Socket);
  Object.entries({ token: 'test-token', worldId: 'history-world', federationId: 'history-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fireEvent.click(screen.getByRole('link', { name: 'Titles' }));
  await screen.findByRole('heading', { name: 'World Championship' });
  const historyRequests = () => fetchMock.mock.calls.map(([path]) => path).filter(path => path.endsWith('/history'));

  const reigns = within(await screen.findByRole('list', { name: 'World Championship reign history' }))
    .getAllByRole('listitem').map(item => item.textContent);
  expect(reigns).toEqual([
    'Nova ReyesCurrent2026-01-15 – present | 1 defense',
    'Ivy Steel2026-01-01 – 2026-01-15 | 2 defenses',
  ]);
  expect(historyRequests()).toEqual([historyPath('world')]);

  const drawer = () => within(screen.getByRole('complementary', { name: 'Championship inspection drawer' }));
  fireEvent.click(screen.getByRole('cell', { name: 'Television Championship' }));
  expect((await drawer().findByRole('alert')).textContent).toContain('History unavailable');
  tvHistoryFails = false;
  fireEvent.click(drawer().getByRole('button', { name: 'Retry' }));
  expect(await drawer().findByText('No reigns recorded yet.')).toBeDefined();
  expect(drawer().queryByRole('alert')).toBeNull();

  fireEvent.click(screen.getByRole('cell', { name: 'World Championship' }));
  await screen.findByRole('list', { name: 'World Championship reign history' });
  worldChampion = { current_holder_id: 'nova', defenses: 2 };
  await act(async () => Socket.current.onmessage?.({ data: JSON.stringify({ type: 'tick', tick: 2 }) }));
  const worldRow = () => within(screen.getByRole('cell', { name: 'World Championship' }).closest('tr')!);
  await worldRow().findByText('2');
  await vi.waitFor(() => expect(historyRequests()).toEqual([
    historyPath('world'), historyPath('tv'), historyPath('tv'), historyPath('world'), historyPath('world'),
  ]));
});

it('shows a newly booked show with its Build Card action after the dashboard reloads', async () => {
  const endpoint = '/game/federations/shows-fed/shows';
  const date = '2026-01-01';
  const laterShows = Array.from({ length: 20 }, (_, index) => ({
    id: `later-${index}`,
    name: `Future Event ${20 - index}`,
    game_date: `2026-02-${String(20 - index).padStart(2, '0')}`,
    is_completed: false,
  }));
  const created = {
    id: 'new-show', name: 'Summit Live Event', game_date: date,
    federation_id: 'shows-fed', show_type: 'weekly', venue: 'Local Arena', is_completed: false,
    booked_segments: 0,
  };
  const soonestFirst = [...laterShows].reverse();
  let booked = false;
  const fetch = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === endpoint && options?.method === 'POST') {
      booked = true;
      return Response.json(created, { status: 201 });
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'shows-user', username: 'promoter' },
      '/game/worlds/shows-world': { current_game_date: date },
      '/game/federations/shows-fed': { name: 'Summit Wrestling', short_name: 'Summit' },
      [`${endpoint}?limit=20`]: laterShows,
      [`${endpoint}?limit=20&order=booking`]: booked ? [created, ...soonestFirst.slice(0, 19)] : soonestFirst,
      '/game/shows/new-show/card': { show: created, segments: [] },
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  });
  vi.stubGlobal('fetch', fetch);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'shows-world', federationId: 'shows-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  const dashboard = render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fireEvent.click(screen.getByRole('link', { name: 'Shows' }));
  expect(await screen.findByRole('heading', { name: 'Future Event 1' })).toBeTruthy();
  expect(screen.queryByRole('heading', { name: created.name })).toBeNull();

  await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Book New Show' })));
  expect(fetch).toHaveBeenCalledWith(endpoint, expect.objectContaining({ method: 'POST' }));
  expect(screen.getByRole('heading', { name: created.name })).toBeTruthy();

  dashboard.unmount();
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fireEvent.click(screen.getByRole('link', { name: 'Shows' }));
  expect(await screen.findByRole('heading', { name: 'Future Event 1' })).toBeTruthy();
  const newShow = screen.getByRole('article', { name: created.name });
  expect(within(newShow).getByText('Empty card')).toBeTruthy();
  // Your next show comes first, ahead of the booking form.
  const [firstShow] = within(screen.getByRole('region', { name: 'Coming up' })).getAllByRole('article');
  expect(firstShow).toBe(newShow);
  fireEvent.click(within(newShow).getByRole('link', { name: `Build card: ${created.name}` }));
  expect(window.location.pathname).toBe('/show/new-show/book');
  await screen.findByRole('heading', { name: `Card Builder: ${created.name}` });
});

it('links to a new card even when all 20 listed shows are scheduled sooner', async () => {
  const endpoint = '/game/federations/capped-fed';
  const shows = Array.from({ length: 20 }, (_, index) => ({
    id: `earlier-${index}`, name: `Earlier Show ${index + 1}`, game_date: '2026-01-05',
  }));
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    if (path === `${endpoint}/shows` && options?.method === 'POST') {
      return Response.json({ id: 'later-show', name: 'Summit Live Event', game_date: '2026-01-12' }, { status: 201 });
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'capped-user', username: 'promoter' },
      '/game/worlds/capped-world': { current_game_date: '2026-01-04' },
      [endpoint]: { name: 'Summit Wrestling', short_name: 'Summit' },
      [`${endpoint}/shows?limit=20&order=booking`]: shows,
      '/game/worlds/capped-world/federations/capped-fed/audience': { current: null, shows: [] },
    };
    return Response.json(responses[path] ?? []);
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'capped-world', federationId: 'capped-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fireEvent.click(screen.getByRole('link', { name: 'Shows' }));
  fireEvent.change(screen.getByLabelText('Show date'), { target: { value: '2026-01-12' } });
  await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Book New Show' })));
  expect(screen.queryByRole('heading', { name: 'Summit Live Event' })).toBeNull();
  expect(screen.getByRole('heading', { name: 'Earlier Show 20' })).toBeTruthy();
  const form = screen.getByRole('button', { name: 'Book New Show' }).closest('form')!;
  expect(within(within(form).getByRole('status')).getByRole('link', { name: 'Build Card' }).getAttribute('href'))
    .toBe('/show/later-show/book');
});

it('prefills setup from a show preset while leaving the booking date under promoter control', async () => {
  const endpoint = '/game/federations/preset-fed';
  const fetch = vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'preset-user', username: 'promoter' },
      '/game/worlds/preset-world': { current_game_date: '2026-01-04' },
      '/game/worlds/preset-world/federations/preset-fed/audience': { current: null, shows: [] },
      [endpoint]: { name: 'Summit Wrestling' },
      [`${endpoint}/show-presets`]: [{
        id: 'weekly', name: 'Saturday Spotlight', show_type: 'special', venue: 'Summit Hall', capacity: 1200,
        slots: [{ segment_type: 'promo', position: 1, planned_duration_minutes: 10, match_type: null }],
      }],
    };
    return Response.json(responses[path] ?? []);
  });
  vi.stubGlobal('fetch', fetch);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'preset-world', federationId: 'preset-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fireEvent.click(screen.getByRole('link', { name: 'Shows' }));
  const date = screen.getByLabelText<HTMLInputElement>('Show date');
  fireEvent.change(date, { target: { value: '2026-01-12' } });
  await screen.findByRole('option', { name: 'Saturday Spotlight' });
  fireEvent.change(screen.getByLabelText('Show preset'), { target: { value: 'weekly' } });
  expect(screen.getByLabelText<HTMLInputElement>('Show name').value).toBe('Saturday Spotlight');
  expect(screen.getByLabelText<HTMLSelectElement>('Show type').value).toBe('special');
  expect(screen.getByLabelText<HTMLInputElement>('Venue').value).toBe('Summit Hall');
  expect(screen.getByLabelText<HTMLInputElement>('Capacity').value).toBe('1200');
  expect(date.value).toBe('2026-01-12');
  await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Book New Show' })));
  expect(fetch).toHaveBeenCalledWith(`${endpoint}/shows`, expect.objectContaining({
    method: 'POST', body: JSON.stringify({
      name: 'Saturday Spotlight', show_type: 'special', venue: 'Summit Hall',
      capacity: 1200, game_date: '2026-01-12', preset_id: 'weekly',
    }),
  }));
});

it('distinguishes same-name show presets and applies or deletes the selected ID', async () => {
  const endpoint = '/game/federations/duplicate-fed';
  const presetsEndpoint = `${endpoint}/show-presets`;
  const slot = { segment_type: 'promo', position: 1, planned_duration_minutes: 10, match_type: null };
  const weekly = {
    id: 'weekly-a', name: 'Friday Live', show_type: 'weekly', venue: 'Summit Hall',
    capacity: 1200, slots: [slot],
  };
  const special = {
    id: 'special', name: 'Friday Live', show_type: 'special', venue: 'Riverside Arena',
    capacity: 3200, slots: [slot, { ...slot, position: 2 }],
  };
  let presets = [special, weekly, { ...weekly, id: 'weekly-b' }];
  const fetch = vi.fn(async (path: string, options?: RequestInit) => {
    if (path.startsWith(`${presetsEndpoint}/`) && options?.method === 'DELETE') {
      presets = presets.filter(preset => preset.id !== path.split('/').at(-1));
      return new Response(null, { status: 204 });
    }
    if (path === `${endpoint}/shows` && options?.method === 'POST') {
      return Response.json({ id: 'friday-show', name: special.name }, { status: 201 });
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'duplicate-user', username: 'promoter' },
      '/game/worlds/duplicate-world': { current_game_date: '2026-01-04' },
      '/game/worlds/duplicate-world/federations/duplicate-fed/audience': { current: null, shows: [] },
      [endpoint]: { name: 'Summit Wrestling' },
      [presetsEndpoint]: presets,
    };
    return Response.json(responses[path] ?? []);
  });
  vi.stubGlobal('fetch', fetch);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'duplicate-world', federationId: 'duplicate-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fireEvent.click(screen.getByRole('link', { name: 'Shows' }));

  const picker = screen.getByLabelText('Show preset');
  await within(picker).findAllByRole('option', { name: /^Friday Live/ });
  expect(within(picker).getAllByRole('option').map(option => option.textContent)).toEqual([
    'No preset',
    'Friday Live — Special · Riverside Arena · 2 slots',
    'Friday Live — Weekly · Summit Hall · 1 slot (#1)',
    'Friday Live — Weekly · Summit Hall · 1 slot (#2)',
  ]);

  const specialOption = within(picker).getByRole<HTMLOptionElement>('option', { name: /Special · Riverside Arena/ });
  fireEvent.change(picker, { target: { value: specialOption.value } });
  expect(screen.getByLabelText<HTMLInputElement>('Venue').value).toBe('Riverside Arena');
  await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Book New Show' })));
  expect(fetch).toHaveBeenCalledWith(`${endpoint}/shows`, expect.objectContaining({
    method: 'POST', body: expect.stringContaining('"preset_id":"special"'),
  }));

  const secondWeekly = within(picker).getByRole<HTMLOptionElement>('option', { name: /\(#2\)$/ });
  fireEvent.change(picker, { target: { value: secondWeekly.value } });
  fireEvent.change(screen.getByLabelText('Show name'), { target: { value: 'Different booking name' } });
  const deleteButton = screen.getByRole('button', {
    name: 'Delete Preset', description: 'Selected preset: Friday Live — Weekly · Summit Hall · 1 slot (#2)',
  });
  await act(async () => fireEvent.click(deleteButton));
  expect(fetch.mock.calls.filter(([, options]) => options?.method === 'DELETE').map(([path]) => path))
    .toEqual([`${presetsEndpoint}/weekly-b`]);
  expect(within(picker).getAllByRole<HTMLOptionElement>('option').map(option => option.value))
    .toEqual(['', 'special', 'weekly-a']);
});

it('ignores repeat show bookings until the create request and dashboard refresh settle', async () => {
  const endpoint = '/game/federations/booking-fed/shows';
  const create = deferredResponse();
  const refresh = deferredResponse();
  const postShow = vi.fn()
    .mockReturnValueOnce(create.promise)
    .mockImplementation(() => Response.json({}, { status: 201 }));
  const loadShows = vi.fn()
    .mockImplementationOnce(() => Response.json([]))
    .mockReturnValueOnce(refresh.promise)
    .mockImplementation(() => Response.json([]));
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    if (path === endpoint && options?.method === 'POST') return postShow();
    if (path === `${endpoint}?limit=20&order=booking`) return loadShows();
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'booking-user', username: 'promoter' },
      '/game/federations/booking-fed': { name: 'Summit Wrestling' },
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'booking-world', federationId: 'booking-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fireEvent.click(screen.getByRole('link', { name: 'Shows' }));

  const bookButton = screen.getByRole<HTMLButtonElement>('button', { name: 'Book New Show' });
  act(() => {
    fireEvent.click(bookButton);
    fireEvent.click(bookButton);
  });
  expect(postShow).toHaveBeenCalledTimes(1);
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Booking Show...' }).disabled).toBe(true);

  await act(async () => create.resolve(Response.json({}, { status: 201 })));
  expect(loadShows).toHaveBeenCalledTimes(2);
  const pendingButton = screen.getByRole<HTMLButtonElement>('button', { name: 'Booking Show...' });
  expect(pendingButton.disabled).toBe(true);
  fireEvent.click(pendingButton);
  expect(postShow).toHaveBeenCalledTimes(1);

  await act(async () => refresh.resolve(Response.json([])));
  expect(bookButton.disabled).toBe(false);
  await act(async () => fireEvent.click(bookButton));
  expect(postShow).toHaveBeenCalledTimes(2);
});

it('shows written world news separately from the Live Feed', async () => {
  const headline = 'Weekly Dirt Sheet: Behind the Curtain';
  const rumors = [
    'Summit Wrestling is looking to make a big signing.',
    'Its talent is optimistic.',
    'Rival promoters are watching closely.',
  ];
  const reportHeadline = 'Summit Weekly delivers solid action';
  const reportParagraph = 'Summit Weekly earned an overall rating of 3.5 stars.';
  const liveEvent = 'Summit Wrestling completed a show';
  const rawNarrative = 'The main event drew a big crowd';
  let emitLiveEvent: () => void;
  vi.stubGlobal('WebSocket', class {
    onmessage?: (event: { data: string }) => void;
    constructor(url: string) {
      if (url.includes('/ws/news-world')) {
        emitLiveEvent = () => this.onmessage?.({ data: JSON.stringify({ type: 'show_completed', description: liveEvent }) });
      }
    }
    close() {}
  });
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'news-user', username: 'promoter' },
      '/game/worlds/news-world': { current_game_date: '2026-01-08' },
      '/game/federations/news-fed': { name: 'Summit Wrestling' },
      '/game/worlds/news-world/narrative?limit=20': [{ id: 'event', event_type: 'show', description: rawNarrative }],
      '/game/worlds/news-world/news?limit=20': [{
        id: 'article',
        headline,
        body: `- ${rumors[0]}\n\n- ${rumors[1]}\n- ${rumors[2]}`,
        category: 'dirt_sheet',
        game_date: '2026-01-07',
        source: 'The Ringside Ledger',
        is_kayfabe: false,
      }, {
        id: 'report',
        headline: reportHeadline,
        body: 'Summit Weekly earned an overall\nrating of 3.5 stars.\n\nFans filled the arena.',
        category: 'show_results',
        game_date: '2026-01-06',
        source: 'Summit Report',
        is_kayfabe: true,
      }],
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  }));
  Object.entries({ token: 'test-token', worldId: 'news-world', federationId: 'news-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fireEvent.click(screen.getByRole('link', { name: 'News' }));

  const [dirtSheet, showResults] = await screen.findAllByRole('article');
  const article = within(dirtSheet);
  expect(article.getByRole('heading', { name: headline })).toBeTruthy();
  const list = within(article.getByRole('list'));
  expect(list.getAllByRole('listitem').map(item => item.textContent)).toEqual(rumors);
  expect(within(showResults).getByRole('heading', { name: reportHeadline })).toBeTruthy();
  expect(Array.from(showResults.querySelectorAll('p')).map(p => p.textContent))
    .toEqual(['Summit Report', reportParagraph, 'Fans filled the arena.']);
  expect(article.getByText('dirt sheet')).toBeTruthy();
  expect(article.getByText('The Ringside Ledger')).toBeTruthy();
  expect(article.getByText('2026-01-07').getAttribute('datetime')).toBe('2026-01-07');
  expect(screen.queryByText(rawNarrative)).toBeNull();

  await act(async () => emitLiveEvent());
  expect(screen.queryByText('Live Feed')).toBeNull();
  expect(screen.queryByText(liveEvent)).toBeNull();

  // The live feed sits on the World screen and keeps what arrived meanwhile.
  fireEvent.click(screen.getByRole('link', { name: 'World' }));
  expect(await screen.findByText('Live Feed')).toBeTruthy();
  expect(screen.getByText(liveEvent)).toBeTruthy();
});

function deferredResponse() {
  let resolve!: (response: Response) => void;
  const promise = new Promise<Response>(done => { resolve = done; });
  return { promise, resolve };
}

it('stars a free agent, shows a rival signing after reload, and removes the unavailable prospect', async () => {
  const world = '/game/worlds/scout-world';
  const board = '/game/federations/scout-fed/scouting-shortlist';
  const prospect = { id: 'nova', name: 'Nova Reyes', condition: 100 };
  const adding = deferredResponse();
  let starred = false;
  let signed = false;
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === board && options?.method === 'POST') {
      expect(JSON.parse(options.body as string)).toEqual({ wrestler_id: 'nova' });
      const result = await adding.promise;
      starred = result.ok;
      return result;
    }
    if (path === `${board}/nova` && options?.method === 'DELETE') {
      starred = false;
      return new Response(null, { status: 204 });
    }
    if (path.endsWith('/audience')) return Response.json({ current: null, shows: [] });
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'scout-user', username: 'promoter' },
      '/game/federations/scout-fed': { name: 'Summit Wrestling' },
      [`${world}/free-agents`]: signed ? [] : [prospect],
      [board]: starred ? [{
        wrestler_id: 'nova', wrestler_name: 'Nova Reyes',
        status: signed ? 'signed' : 'free_agent', signed_federation_name: signed ? 'Iron Circuit' : null,
      }] : [],
    };
    return Response.json(responses[path] ?? []);
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'scout-world', federationId: 'scout-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  const dashboard = render(<App />);
  fireEvent.click(await screen.findByRole('link', { name: 'Free Agents (1)' }));

  const freeAgentsTable = screen.getByRole('table', { name: 'Free agents' });
  const freeAgentCols = within(freeAgentsTable).getAllByRole('columnheader');
  expect(freeAgentCols.map(header => header.textContent)).toEqual([
    'Name', 'Alignment', 'Popularity', 'Condition', 'Weekly pay', 'Action',
  ]);
  expect(freeAgentCols.every(header => header.getAttribute('scope') === 'col')).toBe(true);
  expect(freeAgentCols[3].className).toContain('sm:table-cell');
  const novaRowHeader = within(freeAgentsTable).getByRole('rowheader', { name: 'Nova Reyes' });
  expect(novaRowHeader.getAttribute('scope')).toBe('row');

  const boardRegion = () => within(screen.getByRole('region', { name: 'Scouting shortlist' }));
  const star = screen.getByRole('button', { name: 'Star Nova Reyes' }) as HTMLButtonElement;
  await vi.waitFor(() => expect(star.disabled).toBe(false));
  fireEvent.click(star);
  fireEvent.click(star);
  expect(star.disabled).toBe(true);
  expect(fetchMock.mock.calls.filter(([path, options]) => path === board && options?.method === 'POST')).toHaveLength(1);
  await act(async () => adding.resolve(new Response(null, { status: 204 })));
  expect(await boardRegion().findByText('Free agent')).toBeDefined();

  signed = true;
  dashboard.unmount();
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fireEvent.click(screen.getByRole('link', { name: 'Free Agents (0)' }));
  expect(await boardRegion().findByText('Unavailable · Signed by Iron Circuit')).toBeDefined();
  fireEvent.click(boardRegion().getByRole('button', { name: 'Unstar Nova Reyes' }));
  expect(await boardRegion().findByText('No wrestlers shortlisted yet. Star a free agent below to add them.')).toBeDefined();
  expect(fetchMock.mock.calls.some(([path]) => path.startsWith(`${world}/tick`))).toBe(false);
});

async function renderRefreshDashboard() {
  const worldPath = '/game/worlds/refresh-world';
  const federationPath = '/game/federations/refresh-fed';
  const routes = [
    federationPath, `${federationPath}/roster`, `${worldPath}/free-agents`,
    `${worldPath}/federations/refresh-fed/audience`,
    worldPath,
    `${worldPath}/storylines?federation_id=refresh-fed`,
    `${worldPath}/stables?federation_id=refresh-fed`,
    `${worldPath}/manager-bonds?federation_id=refresh-fed`,
  ].sort();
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
  const signing = deferredResponse();
  const submitAction = vi.fn(() => signing.promise);
  const listActions = vi.fn(() => Response.json([]));
  const getAction = vi.fn<(path: string) => Response>(() => Response.json({}, { status: 404 }));
  const advance = deferredResponse();
  let currentGameDate = '2026-01-01';
  const advanceWorld = vi.fn(async () => {
    const result = await advance.promise;
    if (result.ok) currentGameDate = '2026-01-02';
    return result;
  });
  let federationResponse: Promise<Response> | undefined;
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === `${worldPath}/actions` && options?.method === 'POST') return submitAction();
    if (path === `${worldPath}/actions`) return listActions();
    if (path.startsWith(`${worldPath}/actions/`)) return getAction(path);
    if (path === `${worldPath}/tick?days=1` && options?.method === 'POST') return advanceWorld();
    if (path === federationPath && federationResponse) return federationResponse;
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'refresh-user', username: 'promoter' },
      [worldPath]: { current_game_date: currentGameDate, current_tick: 1 },
      [federationPath]: { name: 'Summit Wrestling' },
      [`${worldPath}/free-agents`]: [{ id: 'razor', name: 'Razor Rock', condition: 100 }],
      [`${worldPath}/stables?federation_id=refresh-fed`]: [{ id: 'stable-1', name: 'The Wolfpack' }],
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  });
  vi.stubGlobal('fetch', fetchMock);
  Object.entries({ token: 'test-token', worldId: 'refresh-world', federationId: 'refresh-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  await act(async () => Socket.current.onopen?.());
  fetchMock.mockClear();
  const emit = (type: string, tick?: number | string, world_id?: string) =>
    Socket.current.onmessage?.({ data: JSON.stringify({ type, tick, world_id }) });
  return {
    advance,
    advanceWorld,
    signing,
    submitAction,
    listActions,
    getAction,
    emit,
    burst: (tick: number) => {
      emit('tick', tick);
      emit('show_completed');
      emit('show_completed');
    },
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
    blockRefresh: () => {
      const response = deferredResponse();
      federationResponse = response.promise;
      return (result = Response.json({ name: 'Summit Wrestling' })) => {
        federationResponse = undefined;
        response.resolve(result);
      };
    },
    expectRefreshes: (count: number) => expect(
      fetchMock.mock.calls.map(([path]) => path).filter(path => routes.includes(path)).sort(),
    ).toEqual(Array.from({ length: count }, () => routes).flat().sort()),
  };
}

it.each([
  ['expiring', 'Expiring contract'],
  ['buyout', 'Buyout'],
])('submits an offer of type %s once, locks day actions, and displays the refreshed outcome', async (kind, label) => {
  const post = deferredResponse();
  const submit = vi.fn(() => post.promise);
  let resolved = false;
  const path = '/game/worlds/market/federations/summit/talent-offers';
  const advance = vi.fn(() => {
    resolved = true;
    return Response.json({ current_tick: 2 });
  });
  vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
    if (url === path && options?.method === 'POST') {
      expect(JSON.parse(String(options.body))).toEqual({ wrestler_id: 'ivy', kind, salary_offered: 2000 });
      return submit();
    }
    if (url === '/game/worlds/market/tick?days=1') return advance();
    if (url.endsWith('/audience')) return Response.json({ current: null, shows: [] });
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'promoter', username: 'promoter' },
      '/game/federations/summit': { name: 'Summit Wrestling', budget: 50000 },
      [path]: {
        targets: resolved ? [] : [{
          wrestler_id: 'ivy', wrestler_name: 'Ivy Steele', federation_name: 'Coast Wrestling',
          contract_end_date: '2026-01-07', salary_weekly: 1500, can_make_expiring_offer: true,
          buyout_fee: 6000,
        }],
        offers: resolved ? [{
          id: 'offer', wrestler_name: 'Ivy Steele', kind, salary_offered: 2000,
          buyout_fee: kind === 'buyout' ? 6000 : null, status: 'accepted', expires_date: '2026-01-16',
          outcome: 'Signed with Summit Wrestling.',
        }] : [],
      },
    };
    return Response.json(responses[url] ?? []);
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'market', federationId: 'summit', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  fireEvent.click(await screen.findByRole('link', { name: 'Talent Offers' }));
  const form = within((await screen.findByRole('button', { name: 'Send offer' }, { timeout: 5000 })).closest('form')!);
  fireEvent.change(form.getByLabelText('Wrestler'), { target: { value: 'ivy' } });
  fireEvent.change(form.getByLabelText('Offer type'), { target: { value: kind } });
  expect(form.getByRole('option', { name: label })).toBeTruthy();
  fireEvent.change(form.getByLabelText('Weekly salary'), { target: { value: '2000' } });
  const send = form.getByRole<HTMLButtonElement>('button', { name: 'Send offer' });
  act(() => {
    fireEvent.click(send);
    fireEvent.click(send);
    fireEvent.click(screen.getByRole('button', { name: 'Next Day' }));
  });
  expect(submit).toHaveBeenCalledTimes(1);
  expect(advance).not.toHaveBeenCalled();
  expect(send.disabled).toBe(true);
  await act(async () => post.resolve(Response.json({}, { status: 201 })));
  expect(advance).toHaveBeenCalledTimes(1);
  expect(await screen.findByText('Accepted')).toBeTruthy();
  expect(screen.getByText('2026-01-16')).toBeTruthy();
  expect(screen.getByText('Signed with Summit Wrestling.')).toBeTruthy();
});

it('signs once and advances one day when Sign is clicked twice while pending', async () => {
  const { signing, submitAction, advance, advanceWorld } = await renderRefreshDashboard();
  fireEvent.click(screen.getByRole('link', { name: 'Free Agents (1)' }));
  const getSign = () => screen.getByRole<HTMLButtonElement>('button', { name: 'Sign' });
  const sign = getSign();
  act(() => {
    fireEvent.click(sign);
    fireEvent.click(sign);
  });
  expect(submitAction).toHaveBeenCalledTimes(1);
  expect(advanceWorld).not.toHaveBeenCalled();
  expect(sign.disabled).toBe(true);
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Next Day' }).disabled).toBe(true);
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Next Week' }).disabled).toBe(true);
  fireEvent.click(screen.getByRole('link', { name: 'Factions (1)' }));
  fireEvent.click(await screen.findByRole('button', { name: 'The Wolfpack' }));
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Dissolve' }).disabled).toBe(true);
  fireEvent.click(screen.getByRole('link', { name: 'Free Agents (1)' }));

  await act(async () => signing.resolve(Response.json({ status: 'pending' }, { status: 202 })));
  expect(advanceWorld).toHaveBeenCalledTimes(1);
  expect(getSign().disabled).toBe(true);
  await act(async () => advance.resolve(Response.json({ current_tick: 2 })));
  expect(getSign().disabled).toBe(false);
});

it('reenables Sign without advancing the day when signing fails', async () => {
  const { signing, advanceWorld } = await renderRefreshDashboard();
  fireEvent.click(screen.getByRole('link', { name: 'Free Agents (1)' }));
  const sign = screen.getByRole<HTMLButtonElement>('button', { name: 'Sign' });
  fireEvent.click(sign);
  await act(async () => signing.resolve(Response.json({ message: 'Could not sign' }, { status: 500 })));
  expect(screen.getByText('Could not sign')).toBeTruthy();
  expect(advanceWorld).not.toHaveBeenCalled();
  expect(sign.disabled).toBe(false);
  expect(screen.queryByRole('status')?.textContent ?? '').toBe('');
});

it('shows the completed signing receipt for the submitted ID, not the newest action', async () => {
  const { signing, advance, getAction } = await renderRefreshDashboard();
  getAction.mockReturnValueOnce(Response.json(
    { id: 'new-signing', action_type: 'sign_wrestler', status: 'completed' },
  ));
  fireEvent.click(screen.getByRole('link', { name: 'Free Agents (1)' }));
  fireEvent.click(screen.getByRole('button', { name: 'Sign' }));
  await act(async () => signing.resolve(Response.json({ id: 'new-signing', status: 'pending' }, { status: 202 })));
  expect(getAction).not.toHaveBeenCalled();
  await act(async () => advance.resolve(Response.json({ current_tick: 2 })));

  expect(getAction).toHaveBeenCalledExactlyOnceWith('/game/worlds/refresh-world/actions/new-signing');
  expect(screen.getByRole('status').textContent).toBe('Signing Razor Rock: completed.');
  fireEvent.click(screen.getByRole('button', { name: 'Dismiss action receipt' }));
  expect(screen.getByRole('status').textContent).toBe('');
});

it('looks up the tracked signing beyond page one', async () => {
  const { signing, advance, listActions, getAction } = await renderRefreshDashboard();
  listActions.mockReturnValueOnce(Response.json(Array.from({ length: 50 }, (_, i) => ({
    id: `newer-${i}`, status: 'failed',
  }))));
  getAction.mockReturnValueOnce(Response.json({ id: 'older-signing', status: 'completed' }));
  fireEvent.click(screen.getByRole('link', { name: 'Free Agents (1)' }));
  fireEvent.click(screen.getByRole('button', { name: 'Sign' }));
  await act(async () => signing.resolve(Response.json({ id: 'older-signing', status: 'pending' }, { status: 202 })));
  await act(async () => advance.resolve(Response.json({ current_tick: 2 })));

  expect(screen.getByRole('status').textContent).toBe('Signing Razor Rock: completed.');
  expect(getAction).toHaveBeenCalledExactlyOnceWith('/game/worlds/refresh-world/actions/older-signing');
  expect(listActions).not.toHaveBeenCalled();
});

it('rechecks a pending signing on later same-world socket ticks, then stops once complete', async () => {
  const { signing, advance, getAction, submitAction, emit } = await renderRefreshDashboard();
  getAction
    .mockReturnValueOnce(Response.json({ id: 'new-signing', status: 'pending' }))
    .mockReturnValueOnce(Response.json({ id: 'new-signing', status: 'completed' }));
  fireEvent.click(screen.getByRole('link', { name: 'Free Agents (1)' }));
  fireEvent.click(screen.getByRole('button', { name: 'Sign' }));
  await act(async () => signing.resolve(Response.json({ id: 'new-signing', status: 'pending' }, { status: 202 })));
  await act(async () => advance.resolve(Response.json({ current_tick: 2 })));

  await act(async () => emit('tick', 3, 'other-world'));
  expect(screen.getByRole('status').textContent).toBe('Signing Razor Rock: pending.');
  await act(async () => emit('tick', 3, 'refresh-world'));
  expect(screen.getByRole('status').textContent).toBe('Signing Razor Rock: completed.');
  await act(async () => emit('tick', 4, 'refresh-world'));
  expect(getAction).toHaveBeenCalledTimes(2);
  expect(submitAction).toHaveBeenCalledTimes(1);
});

it('reports a failed dissolution separately from a successful day advance', async () => {
  const { signing, advance, getAction } = await renderRefreshDashboard();
  getAction.mockReturnValueOnce(Response.json(
    { id: 'dissolution', status: 'failed', result: { error: 'Internal stable error' } },
  ));
  fireEvent.click(screen.getByRole('link', { name: 'Factions (1)' }));
  fireEvent.click(screen.getByRole('button', { name: 'The Wolfpack' }));
  fireEvent.click(screen.getByRole('button', { name: 'Dissolve' }));
  const confirmRow = screen.getByRole('group', { name: 'Confirm' });
  expect(confirmRow.textContent).toContain("Dissolve The Wolfpack? This can't be undone.");
  fireEvent.click(within(confirmRow).getByRole('button', { name: 'Dissolve' }));
  await act(async () => signing.resolve(Response.json({ id: 'dissolution', status: 'pending' }, { status: 202 })));
  await act(async () => advance.resolve(Response.json({ current_tick: 2 })));

  expect(screen.getByText(/Promoter Mode \| 2026-01-02/)).toBeDefined();
  expect(screen.getByRole('status').textContent).toBe("Dissolving The Wolfpack: failed. Your action didn't go through.");
  expect(screen.queryByText(/Internal stable error/)).toBeNull();
});

it.each(['before', 'after'] as const)('refreshes once when the tick burst arrives %s the Next Day response', async (when) => {
  const { advance, burst, expectRefreshes } = await renderRefreshDashboard();
  fireEvent.click(screen.getByRole('button', { name: 'Next Day' }));
  if (when === 'before') await act(async () => burst(2));
  await act(async () => advance.resolve(Response.json({ current_tick: 2 })));
  if (when === 'after') await act(async () => burst(2));
  expectRefreshes(1);
});

it('refreshes once for an external tick and its completed shows', async () => {
  const { burst, expectRefreshes } = await renderRefreshDashboard();
  await act(async () => burst(2));
  expectRefreshes(1);
});

it('refreshes on reconnect and when a show arrives without a tick after reconnect', async () => {
  const { burst, emit, reconnect, expectRefreshes } = await renderRefreshDashboard();
  await act(async () => burst(2));
  await act(reconnect);
  expectRefreshes(2);
  await act(async () => emit('show_completed'));
  expectRefreshes(3);
});

it('coalesces genuinely newer requests during a load into one trailing refresh', async () => {
  const { blockRefresh, burst, emit, expectRefreshes } = await renderRefreshDashboard();
  const unblock = blockRefresh();
  await act(async () => burst(2));
  await act(async () => { burst(3); burst(4); });
  expectRefreshes(1);
  await act(async () => unblock());
  expectRefreshes(2);
  await act(async () => emit('show_completed'));
  expectRefreshes(2);
});

it.each([10, 100])('refreshes after a non-increasing socket tick resets coverage to %i', async (tick) => {
  const { blockRefresh, burst, expectRefreshes } = await renderRefreshDashboard();
  const unblock = blockRefresh();
  await act(async () => burst(100));
  await act(async () => burst(tick));
  expectRefreshes(1);
  await act(async () => unblock());
  expectRefreshes(2);
  await act(async () => burst(tick + 1));
  expectRefreshes(3);
});

it('refreshes after Next Day without a socket notification', async () => {
  const { advance, expectRefreshes } = await renderRefreshDashboard();
  fireEvent.click(screen.getByRole('button', { name: 'Next Day' }));
  await act(async () => advance.resolve(Response.json({ current_tick: 2 })));
  expectRefreshes(1);
});

it('retries a failed dashboard load on a later completed show for the same tick', async () => {
  const { blockRefresh, burst, emit, expectRefreshes } = await renderRefreshDashboard();
  const unblock = blockRefresh();
  await act(async () => burst(2));
  await act(async () => emit('show_completed'));
  expectRefreshes(1);
  await act(async () => unblock(Response.json({ message: 'Could not load federation' }, { status: 500 })));
  expect(screen.getByText('Could not load federation')).toBeTruthy();
  expectRefreshes(1);
  await act(async () => emit('show_completed'));
  expectRefreshes(2);
  await act(async () => emit('show_completed'));
  expectRefreshes(2);
});

it('still refreshes for malformed ticks and for deferred events when Next Day fails', async () => {
  const { advance, burst, emit, expectRefreshes } = await renderRefreshDashboard();
  await act(async () => emit('tick', 'unknown'));
  expectRefreshes(1);
  fireEvent.click(screen.getByRole('button', { name: 'Next Day' }));
  await act(async () => burst(2));
  expectRefreshes(1);
  await act(async () => advance.resolve(Response.json({ message: 'Could not advance' }, { status: 500 })));
  expect(screen.getByText('Could not advance')).toBeTruthy();
  expectRefreshes(2);
});

it('shows a Locker Room badge for waiting requests and lets the promoter answer them', async () => {
  const intents = {
    federation_id: 'locker-fed',
    pending_count: 1,
    intents: [{
      id: 'req-1', world_id: 'locker-world', federation_id: 'locker-fed', wrestler_id: 'atlas',
      wrestler_name: 'Atlas Stone', intent_type: 'title_shot', target_wrestler_id: null, target_wrestler_name: null,
      championship_id: 'belt', payload: {}, source: 'agent', status: 'pending', created_date: '2026-03-02',
      resolved_date: null as string | null, resolution_note: null,
    }],
  };
  const fetchMock = vi.fn(async (...args: [string, RequestInit?]) => {
    const [path] = args;
    if (path === '/game/intents/req-1/resolve') {
      intents.pending_count = 0;
      intents.intents[0] = { ...intents.intents[0], status: 'granted', resolved_date: '2026-03-02' };
      return Response.json(intents.intents[0]);
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'locker-user', username: 'promoter' },
      '/game/federations/locker-fed': { name: 'Summit Wrestling', budget: 50000 },
      '/game/federations/locker-fed/intents': intents,
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'locker-world', federationId: 'locker-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);

  fireEvent.click(await screen.findByLabelText('1 waiting'));
  const row = await screen.findByRole('listitem', { name: 'Atlas Stone wants a title shot' });
  await act(async () => { fireEvent.click(within(row).getByRole('button', { name: 'Grant' })); });

  expect(fetchMock).toHaveBeenCalledWith('/game/intents/req-1/resolve', expect.objectContaining({
    method: 'POST', body: JSON.stringify({ decision: 'grant' }),
  }));
  expect(await screen.findByText('Nobody is waiting on an answer.')).toBeDefined();
  expect(screen.queryByLabelText('1 waiting')).toBeNull();
});

it('loads the creative plan only when the Creative tab opens and saves a tier move', async () => {
  const plan = {
    federation_id: 'plan-fed', identity: 'Workrate first', long_term_goal: 'Make a new star', roster_size: 4, min_roster: 4,
    unplaced: [], drift_warnings: [], trajectories: [], title_pipelines: [], planned_storylines: [], upcoming_ppvs: [],
    adaptation_log: [],
    tiers: [
      { tier: 'main_event', label: 'Main event', expected_popularity: 70, wrestlers: [] },
      { tier: 'midcard', label: 'Midcard', expected_popularity: 40, wrestlers: [{
        id: 'dax', name: 'Dax Hale', popularity: 41, is_injured: false, direction: null, protected: false,
        weeks_at_tier: 0, drift: null,
      }] },
    ],
  };
  const fetchMock = vi.fn(async (...args: [string, RequestInit?]) => {
    const [path, options] = args;
    if (path === '/game/federations/plan-fed/vision' && options?.method === 'PUT') {
      return Response.json({ ...plan, adaptation_log: [{ date: '2026-03-02', change: 'Dax Hale moved from midcard to main event', reason: 'promoter' }] });
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'plan-user', username: 'promoter' },
      '/game/federations/plan-fed': { name: 'Summit Wrestling', budget: 50000 },
      '/game/federations/plan-fed/intents': { federation_id: 'plan-fed', pending_count: 0, intents: [] },
      '/game/federations/plan-fed/vision': plan,
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'plan-world', federationId: 'plan-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);

  const tab = await screen.findByRole('link', { name: 'Creative' });
  expect(fetchMock.mock.calls.some(([path]) => path === '/game/federations/plan-fed/vision')).toBe(false);
  fireEvent.click(tab);
  expect(await screen.findByText('Workrate first')).toBeDefined();
  await act(async () => {
    fireEvent.change(screen.getByRole('combobox', { name: 'Tier for Dax Hale' }), { target: { value: 'main_event' } });
  });
  expect(fetchMock).toHaveBeenCalledWith('/game/federations/plan-fed/vision', expect.objectContaining({
    method: 'PUT', body: JSON.stringify({ tiers: { dax: 'main_event' } }),
  }));
  expect(await screen.findByText('Dax Hale moved from midcard to main event')).toBeDefined();
});

it('gives each promoter screen its own address', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'url-user', username: 'promoter' },
      '/game/federations/url-fed': { name: 'Summit Wrestling', budget: 50000 },
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'url-world', federationId: 'url-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));

  // A direct link opens that screen.
  window.history.replaceState(null, '', '/promoter/news');
  const first = render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  const nav = within(screen.getByRole('navigation', { name: 'Promoter screens' }));
  expect(nav.getByRole('link', { name: 'News' }).getAttribute('aria-current')).toBe('page');
  expect(nav.getByRole('link', { name: 'War Room' }).getAttribute('aria-current')).toBeNull();

  // Choosing a screen changes the address.
  fireEvent.click(nav.getByRole('link', { name: 'Titles' }));
  expect(window.location.pathname).toBe('/promoter/titles');
  expect(nav.getByRole('link', { name: 'Titles' }).getAttribute('aria-current')).toBe('page');
  fireEvent.click(nav.getByRole('link', { name: 'War Room' }));
  expect(window.location.pathname).toBe('/promoter');
  first.unmount();

  // An unknown screen falls back to the War Room.
  window.history.replaceState(null, '', '/promoter/not-a-screen');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  expect(window.location.pathname).toBe('/promoter');
  expect(screen.getByRole('link', { name: 'War Room' }).getAttribute('aria-current')).toBe('page');
});

it('keeps the shared-world panels on the World screen instead of under every screen', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'world-user', username: 'promoter' },
      '/game/federations/world-fed': { name: 'Summit Wrestling', budget: 50000 },
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'world-world', federationId: 'world-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter/roster');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  expect(screen.queryByText('Live Feed')).toBeNull();
  expect(screen.queryByRole('link', { name: 'Shows Hub - View All Results' })).toBeNull();

  fireEvent.click(screen.getByRole('link', { name: 'World' }));
  expect(window.location.pathname).toBe('/promoter/world');
  expect(screen.getByText('Live Feed')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Shows Hub - View All Results' }).getAttribute('href')).toBe('/shows');
  // A solo world keeps the day buttons on every screen.
  expect(screen.getByRole('button', { name: 'Next Day' })).toBeTruthy();
});

it('scopes warroom tick refreshes and avoids fetching unrelated tab slices', async () => {
  const worldPath = '/game/worlds/scope-world';
  const fedPath = '/game/federations/scope-fed';
  class Socket {
    static current: Socket;
    onmessage?: (event: { data: string }) => void;
    constructor(url: string) { if (url.includes('/ws/scope-world')) Socket.current = this; }
    close() {}
  }
  const fetchMock = vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'scope-user', username: 'promoter' },
      [worldPath]: { current_game_date: '2026-01-01', current_tick: 1 },
      [fedPath]: { name: 'Summit Wrestling', budget: 50000 },
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', Socket);
  Object.entries({ token: 'test-token', worldId: 'scope-world', federationId: 'scope-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });
  fetchMock.mockClear();

  await act(async () => Socket.current.onmessage?.({ data: JSON.stringify({ type: 'tick', tick: 2, world_id: 'scope-world' }) }));
  const paths = fetchMock.mock.calls.map(([path]) => String(path));
  expect(paths.some(p => p.includes('/news'))).toBe(false);
  expect(paths.some(p => p.includes('/talent-offers'))).toBe(false);
  expect(paths.some(p => p.includes('/championships'))).toBe(false);
  expect(paths.some(p => p.includes('/shows'))).toBe(false);
  expect(paths.some(p => p.includes('/scouting-shortlist'))).toBe(false);
  expect(paths.some(p => p.includes('/managers'))).toBe(false);
  expect(paths).toContain(`${worldPath}/storylines?federation_id=scope-fed`);
});

it('switches to titles with an outside champion and renders holder_name with zero getWrestler calls', async () => {
  const fetchMock = vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'outside-user', username: 'promoter' },
      '/game/worlds/outside-world': { current_game_date: '2026-01-01', current_tick: 1 },
      '/game/federations/outside-fed': { name: 'Summit Wrestling' },
      '/game/federations/outside-fed/roster': [{ id: 'ivy', name: 'Ivy Steel' }],
      '/game/federations/outside-fed/championships': [
        { id: 'openweight', name: 'Openweight Championship', current_holder_id: 'outsider-1', holder_name: 'Atlas Vance', prestige: 55, defenses: 2 },
      ],
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'outside-world', federationId: 'outside-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });

  fireEvent.click(screen.getByRole('link', { name: 'Titles' }));
  expect(await screen.findByText('Atlas Vance')).toBeTruthy();
  const paths = fetchMock.mock.calls.map(([path]) => String(path));
  expect(paths.some(p => p.startsWith('/game/wrestlers/'))).toBe(false);
});

it('refreshes only the mutated slice for +Heat on warroom and creating a faction on factions', async () => {
  const worldPath = '/game/worlds/mut-world';
  const fedPath = '/game/federations/mut-fed';
  let heat = 40;
  let stables: unknown[] = [];
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/storylines/sl-1' && options?.method === 'PATCH') {
      heat = 50;
      return Response.json({ id: 'sl-1', heat });
    }
    if (path === `${worldPath}/stables` && options?.method === 'POST') {
      stables = [{ id: 'st-1', name: 'The Wolfpack', alignment: 'heel', heat: 50, prestige: 50, cohesion: 80, members: [] }];
      return Response.json(stables[0], { status: 201 });
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'mut-user', username: 'promoter' },
      [worldPath]: { current_game_date: '2026-01-01', current_tick: 1 },
      [fedPath]: { name: 'Summit Wrestling' },
      [`${fedPath}/roster`]: [
        { id: 'w1', name: 'Ivy Steel', alignment: 'face', popularity: 70, condition: 90, is_injured: false, is_npc: false },
        { id: 'w2', name: 'Nova Reyes', alignment: 'heel', popularity: 65, condition: 95, is_injured: false, is_npc: false },
      ],
      [`${worldPath}/storylines?federation_id=mut-fed`]: [
        { id: 'sl-1', name: 'Title Clash', storyline_type: 'feud', status: 'active', heat },
      ],
      [`${worldPath}/stables?federation_id=mut-fed`]: stables,
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'mut-world', federationId: 'mut-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByText(/Promoter Mode \| 2026-01-01/);
  await screen.findByText('Title Clash');
  await act(async () => {});
  fetchMock.mockClear();

  await act(async () => fireEvent.click(screen.getByRole('button', { name: '+Heat' })));
  expect(fetchMock.mock.calls.map(([p, o]) => `${o?.method ?? 'GET'} ${p}`)).toEqual([
    'PATCH /game/storylines/sl-1',
    `GET ${worldPath}/storylines?federation_id=mut-fed`,
  ]);

  fireEvent.click(screen.getByRole('link', { name: 'Factions' }));
  fireEvent.click(screen.getByRole('button', { name: 'Form Faction' }));
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'The Wolfpack' } });
  fireEvent.change(screen.getByLabelText('Leader'), { target: { value: 'w1' } });
  fireEvent.click(screen.getByLabelText('Nova Reyes'));
  fetchMock.mockClear();

  await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Create Faction' })));
  expect(fetchMock.mock.calls.map(([p, o]) => `${o?.method ?? 'GET'} ${p}`)).toEqual([
    `POST ${worldPath}/stables`,
    `GET ${worldPath}/stables?federation_id=mut-fed`,
  ]);
});

it('issues api.getTurn only once when rendering the world tab', async () => {
  const worldPath = '/game/worlds/turn-world';
  const fedPath = '/game/federations/turn-fed';
  class Socket {
    static current: Socket;
    onmessage?: (event: { data: string }) => void;
    constructor(url: string) { if (url.includes('/ws/turn-world')) Socket.current = this; }
    close() {}
  }
  let currentDate = '2026-01-01';
  const sharedTurn = {
    world_id: 'turn-world',
    shared: true,
    tick_mode: 'host',
    current_tick: 1,
    current_game_date: '2026-01-01',
    is_host: true,
    can_advance: true,
    you_are_ready: false,
    players: [{ name: 'Summit Wrestling', player_type: 'promoter', is_host: true, ready: false, days: null, is_you: true }],
  };
  const fetchMock = vi.fn(async (path: string) => {
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'turn-user', username: 'promoter' },
      [worldPath]: { current_game_date: currentDate, current_tick: 1 },
      [fedPath]: { name: 'Summit Wrestling', budget: 50000 },
      [`${worldPath}/turn`]: { ...sharedTurn, current_game_date: currentDate },
      [`${worldPath}/invites`]: [{
        id: 'inv-1', world_id: 'turn-world', code: 'HOST1234', expires_at: '2026-12-16T00:00:00',
        max_uses: 1, uses: 0, revoked_at: null, created_at: '2026-12-09T00:00:00', state: 'open', role: 'player',
      }],
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', Socket);
  Object.entries({ token: 'test-token', worldId: 'turn-world', federationId: 'turn-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter/world');
  render(<App />);
  expect(await screen.findByText('HOST1234')).toBeTruthy();

  fetchMock.mockClear();
  currentDate = '2026-01-02';
  await act(async () => {
    Socket.current.onmessage?.({ data: JSON.stringify({ type: 'tick', tick: 2, world_id: 'turn-world' }) });
  });
  await screen.findByText(/Promoter Mode \| 2026-01-02/);
  await vi.waitFor(() => expect(fetchMock.mock.calls.some(([path]) => path === `${worldPath}/invites`)).toBe(true));

  const turnCalls = fetchMock.mock.calls.filter(([path]) => path === `${worldPath}/turn`);
  expect(turnCalls).toHaveLength(1);
});

it('defers 14 WebSocket ticks during a running background advance job and runs one coalesced refresh on completion', async () => {
  const worldPath = '/game/worlds/bg-world';
  const fedPath = '/game/federations/bg-fed';
  class Socket {
    static current: Socket;
    onmessage?: (event: { data: string }) => void;
    constructor(url: string) { if (url.includes('/ws/bg-world')) Socket.current = this; }
    close() {}
  }
  const runningJob = {
    id: 'job-1', world_id: 'bg-world', started_by: 'bg-user', status: 'running',
    days_total: 14, days_done: 0, until: 'next_ppv', ppv_name: 'Summer Siege',
    start_date: '2026-01-01', target_date: '2026-01-15', game_date: '2026-01-01',
    stop_requested: false, error: null, started_at: 'now', finished_at: null,
  };
  let currentDate = '2026-01-01';
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === `${worldPath}/advance` && options?.method === 'POST') {
      return Response.json(runningJob, { status: 202 });
    }
    if (path === `${worldPath}/advance`) return new Response(null, { status: 204 });
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'bg-user', username: 'promoter' },
      [worldPath]: { current_game_date: currentDate, current_tick: 1 },
      [fedPath]: { name: 'Summit Wrestling', budget: 50000 },
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', Socket);
  Object.entries({ token: 'test-token', worldId: 'bg-world', federationId: 'bg-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  await screen.findByRole('heading', { name: 'Summit Wrestling' });

  fireEvent.click(screen.getByRole('button', { name: 'To next PPV' }));
  expect(await screen.findByText('Advancing to Summer Siege: day 0 of 14')).toBeTruthy();
  fetchMock.mockClear();

  for (let day = 1; day <= 14; day++) {
    await act(async () => {
      Socket.current.onmessage?.({ data: JSON.stringify({ type: 'tick', tick: day + 1, world_id: 'bg-world' }) });
      if (day < 14) {
        Socket.current.onmessage?.({ data: JSON.stringify({ type: 'advance', job: { ...runningJob, days_done: day } }) });
      }
    });
  }
  expect(fetchMock).not.toHaveBeenCalled();

  currentDate = '2026-01-15';
  await act(async () => {
    Socket.current.onmessage?.({ data: JSON.stringify({ type: 'advance', job: { ...runningJob, days_done: 14, status: 'done' } }) });
  });
  await screen.findByText(/Promoter Mode \| 2026-01-15/);
  const fedCalls = fetchMock.mock.calls.filter(([path]) => path === fedPath);
  expect(fedCalls).toHaveLength(1);
});

it('opens the Analytics screen at /promoter/analytics, highlights it in the sidebar, and refreshes when advancing a day', async () => {
  let currentDate = '2026-06-14';
  let currentTick = 165;
  const fetchMock = vi.fn(async (path: string) => {
    if (path === '/game/auth/me') return Response.json({ id: 'analytics-user', username: 'promoter' });
    if (path === '/game/federations/analytics-fed') return Response.json({ name: 'Ironclad Pro Wrestling', budget: 482500, prestige: 74 });
    if (path === '/game/worlds/analytics-world') return Response.json({ id: 'analytics-world', name: 'Ironclad Universe', current_game_date: currentDate, current_tick: currentTick });
    if (path === '/game/worlds/analytics-world/tick?days=1') {
      currentDate = '2026-06-15';
      currentTick = 166;
      return Response.json({ current_tick: currentTick, current_game_date: currentDate });
    }
    if (path === '/game/analytics/world/analytics-world/summary') {
      return Response.json({
        world_id: 'analytics-world',
        name: 'Ironclad Universe',
        game_date: currentDate,
        tick: currentTick,
        federations: 4,
        wrestlers: 68,
        active_contracts: 54,
        shows_completed: 42,
        total_matches: 218,
        active_storylines: 9,
      });
    }
    if (path === '/game/analytics/world/analytics-world/federation/analytics-fed') {
      return Response.json({
        federation_id: 'analytics-fed',
        name: 'Ironclad Pro Wrestling',
        roster_count: 18,
        balance: 482500,
        shows_completed: 14,
        avg_show_rating: 4.12,
        avg_tv_rating: 3.85,
        avg_gate_revenue: 42800,
        total_gate_revenue: 599200,
      });
    }
    if (path.startsWith('/game/analytics/world/analytics-world/match-quality')) {
      return Response.json({ total_matches: 10, avg_rating: 4.0, min_rating: 3.0, max_rating: 4.5, distribution: { '4.0': 10 } });
    }
    if (path.startsWith('/game/analytics/world/analytics-world/leaderboard')) {
      return Response.json([]);
    }
    if (path === '/game/analytics/llm-usage') {
      return Response.json({ request_count: 5, lifetime_request_count: 5, lifetime_cost_usd: 0.05, hard_limit_usd: 5.0 });
    }
    return Response.json(path.endsWith('/audience') ? { current: null, shows: [] } : []);
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: query.includes('1024px'),
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
  Object.entries({ token: 'test-token', worldId: 'analytics-world', federationId: 'analytics-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter/analytics');
  render(<App />);

  await screen.findByRole('heading', { name: 'Analytics' });
  const nav = within(screen.getByRole('navigation', { name: 'Promoter screens' }));
  expect(nav.getByRole('link', { name: 'Analytics' }).getAttribute('aria-current')).toBe('page');
  expect(await screen.findByText('2026-06-14 (Tick 165)')).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: 'Next Day' }));
  expect(await screen.findByText('2026-06-15 (Tick 166)')).toBeTruthy();
});

it('scouts a shortlisted free agent and shows the narrower ranges', async () => {
  const board = '/game/federations/scout-fed/scouting-shortlist';
  const report = (level: number, ring: [number, number]) => ({
    level, max_level: 3, exact: level === 3, next_cost: level === 3 ? null : 2500,
    ring: { low: ring[0], high: ring[1] },
    stats: { charisma: { low: 40, high: 70 }, mic_skill: { low: 35, high: 65 }, psychology: { low: 45, high: 75 } },
  });
  let level = 0;
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === `${board}/nova/scout` && options?.method === 'POST') {
      level = 1;
      return Response.json(report(1, [55, 75]));
    }
    if (path.endsWith('/audience')) return Response.json({ current: null, shows: [] });
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'scout-user', username: 'promoter' },
      '/game/federations/scout-fed': { name: 'Summit Wrestling' },
      '/game/worlds/scout-world/free-agents': [{ id: 'nova', name: 'Nova Reyes', condition: 100 }],
      [board]: [{ wrestler_id: 'nova', wrestler_name: 'Nova Reyes', status: 'free_agent', signed_federation_name: null,
        scout_level: level, report: level ? report(1, [55, 75]) : report(0, [48, 78]) }],
    };
    return Response.json(responses[path] ?? []);
  });
  vi.stubGlobal('fetch', fetchMock);
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'scout-world', federationId: 'scout-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);
  fireEvent.click(await screen.findByRole('link', { name: 'Free Agents (1)' }));
  const region = within(screen.getByRole('region', { name: 'Scouting shortlist' }));
  expect((await region.findByTestId('scouting-report')).textContent).toContain('Scouting level 0 of 3: Ring 48-78');
  fireEvent.click(region.getByRole('button', { name: 'Scout Nova Reyes' }));
  await vi.waitFor(() => expect(region.getByTestId('scouting-report').textContent).toContain('Ring 55-75'));
});

it('lets two wrestlers shake hands after their feud ends', async () => {
  let shook = false;
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/federations/hs-fed/storylines/feud/handshake' && options?.method === 'POST') {
      shook = true;
      return Response.json({ storyline_id: 'feud', date: '2026-01-01', until: '2026-03-02', wrestlers: [] });
    }
    if (path.startsWith('/game/worlds/hs-world/storylines')) {
      return Response.json([{
        id: 'feud', name: 'Ace vs Brute', storyline_type: 'feud', status: 'resolved', heat: 80,
        resolution: 'Ace beat Brute to end it', end_date: '2026-01-01', participants: [],
        handshake: shook ? { date: '2026-01-01', until: '2026-03-02' } : null,
        handshake_until: shook ? null : '2026-01-15',
      }]);
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'hs-user', username: 'promoter' },
      '/game/worlds/hs-world': { current_game_date: '2026-01-01' },
      '/game/federations/hs-fed': { name: 'Summit Wrestling' },
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'hs-world', federationId: 'hs-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter/storylines');
  render(<App />);
  expect(await screen.findByText(/won't feud again for 60 days/)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Shake hands' }));
  expect((await screen.findByTestId('storyline-handshake')).textContent)
    .toBe('They shook hands on 2026-01-01. No new feud between them until 2026-03-02.');
  expect(screen.queryByRole('button', { name: 'Shake hands' })).toBeNull();
});

it('links storylines, wrestlers, and opens DreamMatchDrawer from top-level Shows navigation', async () => {
  vi.stubGlobal('matchMedia', (query: string) => ({
    matches: true,
    media: query,
    addEventListener: () => {},
    removeEventListener: () => {},
  }));
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path.startsWith('/game/worlds/links-world/storylines')) {
      return Response.json([
        {
          id: 'sl-1',
          name: 'Blood Feud',
          storyline_type: 'feud',
          status: 'active',
          heat: 80,
          participants: [{ wrestler_id: 'w-lone', wrestler_name: 'Lone Wolf', role: 'protagonist' }],
        },
      ]);
    }
    const responses: Record<string, unknown> = {
      '/game/auth/me': { id: 'links-user', username: 'promoter' },
      '/game/federations/links-fed': { name: 'Summit Wrestling', budget: 50000 },
      '/game/federations/links-fed/roster': [
        { id: 'w-lone', name: 'Lone Wolf', popularity: 65, alignment: 'face', condition: 95, is_injured: false, is_npc: true },
      ],
      '/game/federations/links-fed/scouting-shortlist': [
        { wrestler_id: 'w-free', wrestler_name: 'Free Star', status: 'free_agent', signed_federation_name: null },
      ],
      '/game/worlds/links-world/dream-matches': {
        formats: [{ key: 'singles', label: 'Singles', size: 2 }],
        sources: [],
        history: [],
      },
    };
    return Response.json(responses[path] ?? (path.endsWith('/audience') ? { current: null, shows: [] } : []));
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  Object.entries({ token: 'test-token', worldId: 'links-world', federationId: 'links-fed', playerType: 'promoter' })
    .forEach(([key, value]) => localStorage.setItem(key, value));
  window.history.replaceState(null, '', '/promoter');
  render(<App />);

  // War Room: Storyline Heat Tracker + Unaffiliated Talent links
  expect((await screen.findByRole('link', { name: 'Blood Feud' })).getAttribute('href')).toBe('/feuds/sl-1');
  expect(screen.getByRole('link', { name: 'Lone Wolf' }).getAttribute('href')).toBe('/wrestlers/w-lone');

  // Storylines tab: FeudLink + participant WrestlerLink
  fireEvent.click(screen.getByRole('link', { name: 'Storylines' }));
  expect((await screen.findByRole('link', { name: 'Blood Feud' })).getAttribute('href')).toBe('/feuds/sl-1');
  expect(screen.getByRole('link', { name: 'Lone Wolf' }).getAttribute('href')).toBe('/wrestlers/w-lone');

  // Free Agents tab: scouting shortlist WrestlerLink
  fireEvent.click(screen.getByRole('link', { name: /Free Agents/ }));
  expect((await screen.findByRole('link', { name: 'Free Star' })).getAttribute('href')).toBe('/wrestlers/w-free');

  // Top-level Shows navigation: Dream Match opens DreamMatchDrawer without scrolling to CheckpointsPanel
  fireEvent.click(screen.getByRole('button', { name: 'Dream Match' }));
  expect(await screen.findByRole('dialog')).toBeTruthy();
});
