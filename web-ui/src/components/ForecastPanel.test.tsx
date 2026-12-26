// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type CardForecast } from '../api/client';
import ForecastPanel, { rangeText } from './ForecastPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const forecast: CardForecast = {
  show_id: 's', name: 'Monday Brawl', show_type: 'weekly', game_date: '2026-06-02', house_show: false,
  matches: [
    { segment_id: 'g1', match_id: 'm1', position: 1, match_type: 'singles', is_title_match: false,
      wrestlers: ['Cole', 'Dax'], main_event: false, decider: true, rating: { low: 1.8, mid: 2.2, high: 2.6 },
      planned_winner: null, likely_winner: 'Cole', likely_winner_share: 0.6 },
    { segment_id: 'g2', match_id: 'm2', position: 2, match_type: 'singles', is_title_match: true,
      wrestlers: ['Ace', 'Brute'], main_event: true, rating: { low: 3.4, mid: 3.9, high: 4.3 },
      planned_winner: 'Ace', likely_winner: 'Ace', likely_winner_share: 1 },
    { segment_id: 'g3', match_id: 'm3', position: 3, match_type: 'singles', is_title_match: false,
      wrestlers: ['Ghost', 'Cole'], main_event: false, rating: null, reason: 'Needs two wrestlers with stats.' },
  ],
  show_rating: { low: 2.9, mid: 3.3, high: 3.7, flow_bonus: 0.3 },
  money: { capacity: 5000, attendance: { low: 3100, mid: 3350, high: 3600 }, ticket_price: 50,
    gate: { low: 155000, mid: 167500, high: 180000 }, venue_cost: 8000,
    revenue: { low: 147000, mid: 159500, high: 172000 }, tv_rating: { low: 2.1, mid: 2.2, high: 2.3 } },
  runs: 15, note: 'An estimate from 15 runs.',
};

it('forecasts on request and shows each match, the show and the money', async () => {
  const get = vi.spyOn(api, 'getShowForecast').mockResolvedValue(forecast);
  render(<ForecastPanel showId="s" cardKey="a" />);
  fireEvent.click(screen.getByRole('button', { name: 'Forecast this card' }));
  const rows = await screen.findAllByTestId('forecast-match');
  expect(get).toHaveBeenCalledWith('s');
  expect(rows[0].textContent).toContain('Cole vs Dax');
  expect(rows[0].textContent).toContain('2.2 (1.8 to 2.6) stars');
  expect(rows[0].textContent).toContain('Cole wins 60% of runs');
  expect(rows[0].textContent).toContain('decider: one win each');
  expect(rows[1].textContent).not.toContain('decider');
  expect(rows[1].textContent).toContain('planned: Ace');
  expect(rows[2].textContent).toContain('Needs two wrestlers with stats.');
  expect(screen.getByTestId('forecast-show-rating').textContent).toBe('3.3 (2.9 to 3.7) stars');
  expect(screen.getByTestId('forecast-revenue').textContent).toBe('$159,500 ($147,000 to $172,000)');
  expect(screen.getByText('3,350 (3,100 to 3,600) of 5,000')).toBeDefined();
  expect(screen.getByRole('button', { name: 'Forecast again' })).toBeDefined();
});

it('marks a forecast out of date when the card changes', async () => {
  vi.spyOn(api, 'getShowForecast').mockResolvedValue(forecast);
  const { rerender } = render(<ForecastPanel showId="s" cardKey="a" />);
  fireEvent.click(screen.getByRole('button', { name: 'Forecast this card' }));
  await screen.findAllByTestId('forecast-match');
  expect(screen.queryByTestId('forecast-stale')).toBeNull();
  rerender(<ForecastPanel showId="s" cardKey="b" />);
  expect(screen.getByTestId('forecast-stale')).toBeDefined();
});

it('shows the error when the forecast fails', async () => {
  vi.spyOn(api, 'getShowForecast').mockRejectedValue(new Error('This show has already happened.'));
  render(<ForecastPanel showId="s" cardKey="a" />);
  fireEvent.click(screen.getByRole('button', { name: 'Forecast this card' }));
  expect((await screen.findByRole('alert')).textContent).toContain('already happened');
});

it('writes a single value when the range is flat', () => {
  expect(rangeText({ low: 2, mid: 2, high: 2 }, n => n.toFixed(1))).toBe('2.0');
});

it('suggests a running order and applies it in one click', async () => {
  vi.spyOn(api, 'getShowForecast').mockResolvedValue({
    ...forecast,
    running_order: { segment_order: ['g2x', 'g1', 'g3', 'g2'], matches: ['Ghost vs Cole', 'Cole vs Dax', 'Ace vs Brute'],
      flow_bonus_now: 0.3, flow_bonus_after: 0.7, changed: true },
  });
  const apply = vi.fn().mockResolvedValue(undefined);
  render(<ForecastPanel showId="s" cardKey="a" onApplyOrder={apply} />);
  fireEvent.click(screen.getByRole('button', { name: 'Forecast this card' }));
  const box = await screen.findByTestId('running-order');
  expect(box.textContent).toContain('card flow bonus 0.3 to 0.7');
  expect(box.textContent).toContain('Ace vs Brute');
  fireEvent.click(screen.getByRole('button', { name: 'Use this order' }));
  await vi.waitFor(() => expect(apply).toHaveBeenCalledWith(['g2x', 'g1', 'g3', 'g2']));
});

it('shows no suggestion when the order is already right', async () => {
  vi.spyOn(api, 'getShowForecast').mockResolvedValue({
    ...forecast,
    running_order: { segment_order: ['g1', 'g2', 'g3'], matches: [], flow_bonus_now: 0.7, flow_bonus_after: 0.7, changed: false },
  });
  render(<ForecastPanel showId="s" cardKey="a" />);
  fireEvent.click(screen.getByRole('button', { name: 'Forecast this card' }));
  await screen.findAllByTestId('forecast-match');
  expect(screen.queryByTestId('running-order')).toBeNull();
});

it('lists card balance warnings', async () => {
  vi.spyOn(api, 'getShowForecast').mockResolvedValue({
    ...forecast,
    balance: [{ kind: 'no_title_match', message: 'This pay-per-view has no championship match.' }],
  });
  render(<ForecastPanel showId="s" cardKey="a" />);
  fireEvent.click(screen.getByRole('button', { name: 'Forecast this card' }));
  expect((await screen.findByTestId('card-balance')).textContent).toContain('no championship match');
});

it("shows an annual event's prestige from its past editions", async () => {
  vi.spyOn(api, 'getShowForecast').mockResolvedValue({
    ...forecast, show_type: 'ppv',
    money: { ...forecast.money, ppv_buys: { low: 70000, mid: 75000, high: 80000 },
      event_prestige: { prestige: 74, editions: 3, buys_multiplier: 1.096,
        past: [{ date: '2025', rating: 4.2 }, { date: '2024', rating: 4.0 }, { date: '2023', rating: 3.8 }] } },
  });
  render(<ForecastPanel showId="s" cardKey="a" />);
  fireEvent.click(screen.getByRole('button', { name: 'Forecast this card' }));
  expect((await screen.findByTestId('forecast-event-prestige')).textContent).toBe('74 from 3 past editions (+10% buys)');
});
