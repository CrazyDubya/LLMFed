// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

const seg = (id: string, description: string, minutes: number) => ({
  id, segment_type: 'match', match_id: `bout-${id}`, participants: [], description,
  planned_duration_minutes: minutes, is_completed: false,
});

function renderCard(
  segments: unknown[],
  reorder: (body: { segment_order: string[] }) => Response | Promise<Response>,
  show: Record<string, unknown> = { name: 'Upcoming Show', world_id: 'world', federation_id: 'fed', is_completed: false },
) {
  vi.stubGlobal('WebSocket', class { close() {} });
  const fetchMock = vi.fn(async (...[path, options]: [string, RequestInit?]) => {
    if (path === '/game/shows/show/card') return Response.json({ show, segments });
    if (path === '/game/shows/show/card/order' && options?.method === 'PATCH') {
      return reorder(JSON.parse(String(options.body)));
    }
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

const cardOrder = () => screen.getAllByText(/^(Opener|Midcard|Main event)$/).map(el => el.textContent);

it('shows when each segment starts and the running time, and moves a segment down', async () => {
  const segments = [seg('a', 'Opener', 15), seg('b', 'Midcard', 10), seg('c', 'Main event', 0)];
  const reorder = vi.fn((body: { segment_order: string[] }) => Response.json({
    show: {}, segments: body.segment_order.map(id => segments.find(s => s.id === id)),
  }));
  renderCard(segments, reorder);

  await screen.findByText('Opener');
  expect(screen.getByTestId('card-running-time').textContent).toBe('Running time 0:35');
  expect(screen.getAllByTitle('Starts at').map(el => el.textContent)).toEqual(['0:00', '0:15', '0:25']);
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Move Opener up' }).disabled).toBe(true);
  expect(screen.getByRole<HTMLButtonElement>('button', { name: 'Move Main event down' }).disabled).toBe(true);

  fireEvent.click(screen.getByRole('button', { name: 'Move Opener down' }));
  await waitFor(() => expect(reorder).toHaveBeenCalledWith({ segment_order: ['b', 'a', 'c'] }));
  await waitFor(() => expect(cardOrder()).toEqual(['Midcard', 'Opener', 'Main event']));
  expect(screen.getAllByTitle('Starts at').map(el => el.textContent)).toEqual(['0:00', '0:10', '0:25']);
});

it('puts the order back and says why when the move is refused', async () => {
  renderCard(
    [seg('a', 'Opener', 15), seg('b', 'Midcard', 10), seg('c', 'Main event', 20)],
    () => Response.json({ detail: 'Show is already running' }, { status: 409 }),
  );
  await screen.findByText('Opener');
  fireEvent.click(screen.getByRole('button', { name: 'Move Main event up' }));

  expect(await screen.findByText('Show is already running')).toBeDefined();
  expect(cardOrder()).toEqual(['Opener', 'Midcard', 'Main event']);
});

it('offers no moves on a show that has run', async () => {
  const reorder = vi.fn();
  renderCard(
    [seg('a', 'Opener', 15), seg('b', 'Midcard', 10)],
    reorder,
    { name: 'Old Show', world_id: 'world', federation_id: 'fed', is_completed: true },
  );
  await screen.findByText('Opener');
  expect(screen.queryByRole('button', { name: /^Move / })).toBeNull();
  expect(reorder).not.toHaveBeenCalled();
});
