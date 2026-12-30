// @vitest-environment jsdom
import { cleanup, screen, within } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import type { PromotionWar, WarPromotion } from '../api/client';
import PromotionWarPanel from './PromotionWarPanel';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function promotion(overrides: Partial<WarPromotion>): WarPromotion {
  return {
    federation_id: 'fed', name: 'Fed', short_name: null, player_run: false, is_yours: false,
    market_share: 10, momentum: 50, prestige: 50, shows: 0, average_rating: null,
    average_tv_rating: null, weeks_won: 0, best_show: null, ...overrides,
  };
}

const war: PromotionWar = {
  world_id: 'world-1',
  game_date: '2026-03-01',
  since: '2025-12-07',
  weeks: 12,
  promotions: [
    promotion({ federation_id: 'a', name: 'Summit Wrestling', short_name: 'SW', player_run: true, is_yours: true,
      market_share: 41.25, average_rating: 72.4, weeks_won: 5 }),
    promotion({ federation_id: 'b', name: 'Harbor Pro', player_run: true, market_share: 33, average_rating: 70.06,
      weeks_won: 3 }),
    promotion({ federation_id: 'c', name: 'Valley Indie', market_share: 25.75 }),
  ],
  head_to_head: [
    { federation_id: 'a', name: 'Summit Wrestling', wins: 5, opponent_id: 'b', opponent_name: 'Harbor Pro', losses: 3, ties: 1 },
  ],
  recent_weeks: [],
};

it('lists each promotion with its share, rating and weeks won, and the head to head record', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => (
    path === '/game/worlds/world-1/promotion-war'
      ? Response.json(war)
      : Response.json({ message: 'unexpected' }, { status: 500 })
  )));
  localStorage.setItem('token', 'test-token');
  renderWithQuery(<PromotionWarPanel worldId="world-1" />);

  const table = await screen.findByRole('table', { name: 'Promotion War' });
  const colHeaders = within(table).getAllByRole('columnheader');
  expect(colHeaders.map(h => h.textContent)).toEqual(['Promotion', 'Share', 'Rating', 'Weeks won']);
  expect(colHeaders.every(h => h.getAttribute('scope') === 'col')).toBe(true);

  const rows = within(table).getAllByRole('row');
  expect(rows.slice(1).map(r => {
    const rowHeader = within(r).getByRole('rowheader');
    expect(rowHeader.getAttribute('scope')).toBe('row');
    return [rowHeader.textContent, ...within(r).getAllByRole('cell').map(c => c.textContent)];
  })).toEqual([
    ['SW (you)', '41.3%', '72.4', '5'],
    ['Harbor Pro (player)', '33.0%', '70.1', '3'],
    ['Valley Indie', '25.8%', '-', '0'],
  ]);
  expect(screen.getByText('Last 12 weeks')).toBeDefined();
  expect(screen.getByText('Summit Wrestling vs Harbor Pro: 5-3-1')).toBeDefined();
});

it('says when the standings could not be read', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ message: 'World not found' }, { status: 404 })));
  renderWithQuery(<PromotionWarPanel worldId="world-1" />);
  expect((await screen.findByRole('alert')).textContent).toBe('Could not load the promotion war: World not found');
});
