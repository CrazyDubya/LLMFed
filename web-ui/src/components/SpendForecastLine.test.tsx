// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type SpendForecast } from '../api/client';
import SpendForecastLine from './SpendForecastLine';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const base: SpendForecast = {
  world_id: 'w', mode: 'key_moments', budget_usd: 1, estimate_usd: 0.123, calls: 24, shows: 1, taped_calls: 3,
  by_feature: {}, spent_today_usd: 0.2, warning: null, reason: null,
};

it('shows the estimate for the next advance', async () => {
  vi.spyOn(api, 'getSpendForecast').mockResolvedValue(base);
  render(<SpendForecastLine worldId="w" />);
  const line = await screen.findByTestId('spend-forecast');
  expect(line.textContent).toContain('24 calls (1 show), 3 replayed free from the tape.');
  expect(screen.queryByRole('status')).toBeNull();
});

it('warns when the advance would pass the budget', async () => {
  vi.spyOn(api, 'getSpendForecast').mockResolvedValue({ ...base, warning: 'The next advance may spend about $0.12.' });
  render(<SpendForecastLine worldId="w" />);
  expect((await screen.findByRole('status')).textContent).toBe('The next advance may spend about $0.12.');
});

it('shows nothing when the LLM is off for this world', async () => {
  const get = vi.spyOn(api, 'getSpendForecast').mockResolvedValue({ ...base, reason: 'off' });
  const { container } = render(<SpendForecastLine worldId="w" />);
  await vi.waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});
