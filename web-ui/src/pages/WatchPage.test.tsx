// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

const worldId = 'spectated-world';
const listing = `/worlds/${worldId}/shows`;
const result = {
  id: 'past-show', name: 'Winter Clash', game_date: '2026-01-03',
  federation_name: 'Summit Wrestling', is_completed: true, overall_rating: 4.5,
};
const upcoming = {
  id: 'next-show', name: 'Friday Night Live', game_date: '2026-01-09',
  federation_name: 'Summit Wrestling', is_completed: false, booked_segments: 1,
};

function viewWatch(replies: Record<string, unknown> = {}) {
  localStorage.setItem('token', 'spectator-token');
  window.history.replaceState(null, '', `/watch/${worldId}`);
  const responses: Record<string, unknown> = {
    '/game/auth/me': { id: 'spectator', username: 'spectator' },
    [`/game/worlds/${worldId}`]: { name: 'Spectated World', current_game_date: '2026-01-04' },
    [`/game/worlds/${worldId}/news?limit=15`]: [],
    [`/game/worlds/${worldId}/promotion-war`]: { promotions: [] },
    ...replies,
  };
  vi.stubGlobal('WebSocket', class { close() {} });
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path in responses) return Response.json(responses[path]);
    return Response.json({ message: 'Not found' }, { status: 404 });
  }));
  render(<App />);
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

it('opens completed results and upcoming booked cards as a spectator and returns to Watch', async () => {
  viewWatch({
    [`${listing}?status=completed&limit=10&offset=0&include_counts=true`]: {
      shows: [result], counts: { completed: 1 },
    },
    [`${listing}?status=upcoming&limit=10&offset=0&include_counts=true&booked_only=true`]: {
      shows: [upcoming], counts: { upcoming: 1 },
    },
    '/game/shows/past-show/card': {
      show: { ...result, world_id: worldId },
      segments: [{ id: 'past-promo', segment_type: 'promo', participants: [], description: 'Closing speech' }],
    },
    '/game/shows/next-show/card': {
      show: { ...upcoming, world_id: worldId },
      segments: [{ id: 'future-promo', segment_type: 'promo', participants: [], description: 'Opening speech' }],
    },
  });

  const results = await screen.findByRole('region', { name: 'Completed results' });
  const resultLink = await within(results).findByRole('link', { name: result.name });
  expect(resultLink.getAttribute('href')).toBe(`/show/past-show?watch=${worldId}`);
  expect(within(results).getByText('Rating: 4.5')).toBeDefined();
  const cards = await screen.findByRole('region', { name: 'Upcoming booked cards' });
  expect(await within(cards).findByText('1 booked segment')).toBeDefined();
  expect(localStorage.getItem('worldId')).toBeNull();
  expect(localStorage.getItem('playerId')).toBeNull();

  fireEvent.click(resultLink);
  expect(await screen.findByRole('heading', { name: result.name })).toBeDefined();
  expect(screen.getByRole('heading', { name: 'Show Complete' })).toBeDefined();
  expect(window.location.pathname).toBe('/show/past-show');
  fireEvent.click(screen.getByRole('link', { name: 'Back to Watch' }));

  fireEvent.click(await screen.findByRole('link', { name: upcoming.name }));
  expect(await screen.findByRole('heading', { name: upcoming.name })).toBeDefined();
  expect(screen.getByText('Opening speech')).toBeDefined();
  expect(window.location.pathname).toBe('/show/next-show');
  fireEvent.click(screen.getByRole('link', { name: 'Back to Watch' }));
  expect(await screen.findByRole('heading', { name: 'Spectated World' })).toBeDefined();
});

it('pages results independently of the upcoming booked cards', async () => {
  viewWatch({
    [`${listing}?status=completed&limit=10&offset=0&include_counts=true`]: {
      shows: [result], counts: { completed: 11 },
    },
    [`${listing}?status=completed&limit=10&offset=10&include_counts=true`]: {
      shows: [{ ...result, id: 'older-show', name: 'New Year Kickoff' }], counts: { completed: 11 },
    },
    [`${listing}?status=upcoming&limit=10&offset=0&include_counts=true&booked_only=true`]: {
      shows: [], counts: { upcoming: 0 },
    },
  });

  const results = within(await screen.findByRole('region', { name: 'Completed results' }));
  fireEvent.click(await results.findByRole('button', { name: 'Next' }));
  expect(await results.findByRole('link', { name: 'New Year Kickoff' })).toBeDefined();
  expect(results.queryByRole('link', { name: result.name })).toBeNull();
  expect((results.getByRole('button', { name: 'Next' }) as HTMLButtonElement).disabled).toBe(true);
  expect(await screen.findByText('No upcoming booked cards yet.')).toBeDefined();
  fireEvent.click(results.getByRole('button', { name: 'Previous' }));
  expect(await results.findByRole('link', { name: result.name })).toBeDefined();
});

it('opens the watched world record book from WatchPage and returns to Watch', async () => {
  viewWatch({
    [`${listing}?status=completed&limit=10&offset=0&include_counts=true`]: { shows: [], counts: { completed: 0 } },
    [`${listing}?status=upcoming&limit=10&offset=0&include_counts=true&booked_only=true`]: { shows: [], counts: { upcoming: 0 } },
    [`/game/worlds/${worldId}/records`]: {
      world_id: worldId,
      longest_reigns: [],
      best_matches: [],
      win_streaks: [{ wrestler_id: 'w-ace', wrestler: 'Ace', streak: 6, active: true }],
      most_wins: [],
    },
  });

  const recordBookLink = await screen.findByRole('link', { name: 'Record Book' });
  expect(recordBookLink.getAttribute('href')).toBe(`/records?world=${worldId}`);
  fireEvent.click(recordBookLink);

  expect(await screen.findByRole('heading', { name: 'Record book' })).toBeDefined();
  expect(screen.getByRole('link', { name: 'Ace' }).getAttribute('href')).toBe('/wrestlers/w-ace');
  fireEvent.click(screen.getByRole('link', { name: 'Back to Watch' }));
  expect(await screen.findByRole('heading', { name: 'Spectated World' })).toBeDefined();
});
