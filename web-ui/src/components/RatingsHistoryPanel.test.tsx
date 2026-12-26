// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type RatingsHistory } from '../api/client';
import RatingsHistoryPanel from './RatingsHistoryPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const view: RatingsHistory = {
  federation_id: 'f',
  trend: { per_show: 0.25, direction: 'rising' },
  points: [
    { show_id: 'a', date: '2026-01-10', name: 'Week 1', type: 'weekly', rating: 3, tv_rating: 2, viewers: 1500 },
    { show_id: 'b', date: '2026-01-17', name: 'Week 2', type: 'weekly', rating: null, tv_rating: 2.5, viewers: null },
  ],
};

it('draws one point per show, names the trend and shows a tooltip on hover', async () => {
  vi.spyOn(api, 'getRatingsHistory').mockResolvedValue(view);
  render(<RatingsHistoryPanel federationId="f" />);
  expect((await screen.findByTestId('ratings-trend')).textContent).toBe('· Rising, +0.25 a show');
  const points = screen.getAllByTestId('ratings-point');
  expect(points).toHaveLength(2);
  fireEvent.mouseEnter(points[0].parentElement!);
  expect(screen.getByRole('tooltip').textContent).toBe('Week 1, 2026-01-10: TV 2.00, 3.00 stars, 1,500 viewers');
});

it('switches to a table view', async () => {
  vi.spyOn(api, 'getRatingsHistory').mockResolvedValue(view);
  render(<RatingsHistoryPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Show as table' }));
  expect(screen.getAllByTestId('ratings-row').map(r => r.textContent)).toEqual([
    '2026-01-10Week 12.003.001,500', '2026-01-17Week 22.50––',
  ]);
});
