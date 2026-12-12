// @vitest-environment jsdom
import { cleanup, render, screen, waitFor, fireEvent } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type ScenarioProgress } from '../api/client';
import ScenarioPanel from './ScenarioPanel';
import WorldStartPicker, { type WorldStart } from './WorldStartPicker';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const progress: ScenarioProgress = {
  id: 'profit_year', title: 'Turn a profit in a year', goal: 'Have $60,000 in the bank', pitch: 'Bought it.',
  kind: 'budget', target: 60000, start_date: '2026-01-01', deadline: '2026-12-31', status: 'active',
  result: null, finished_on: null, federation_name: 'Mine', current: 30000, fraction: 0.14, days_left: 300,
};

it('shows the goal, days left and progress', async () => {
  vi.spyOn(api, 'getWorldScenario').mockResolvedValue({ scenario: progress });
  render(<ScenarioPanel worldId="w1" />);
  expect(await screen.findByText('Turn a profit in a year')).toBeTruthy();
  expect(screen.getByText('300 days left')).toBeTruthy();
  expect(screen.getByText('$30,000 of $60,000')).toBeTruthy();
});

it('shows the result once settled', async () => {
  vi.spyOn(api, 'getWorldScenario').mockResolvedValue({
    scenario: { ...progress, status: 'won', result: 'Mine did it.' },
  });
  render(<ScenarioPanel worldId="w1" />);
  expect(await screen.findByText('Mine did it.')).toBeTruthy();
  expect(screen.getByText('Won')).toBeTruthy();
});

it('stays hidden without a scenario', async () => {
  vi.spyOn(api, 'getWorldScenario').mockResolvedValue({ scenario: null });
  const { container } = render(<ScenarioPanel worldId="w1" />);
  await waitFor(() => expect(api.getWorldScenario).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('the start picker offers a premise and scenarios', async () => {
  vi.spyOn(api, 'listScenarios').mockResolvedValue([{
    id: 'territory', title: 'Run the territory', pitch: "It's 1985.", goal: 'Double your fan base',
    weeks: 39, start_budget: 40000, start_prestige: 20,
  }]);
  const changes: WorldStart[] = [];
  const client = new QueryClient();
  const { rerender } = render(
    <QueryClientProvider client={client}><WorldStartPicker value={{ kind: 'classic' }} onChange={v => changes.push(v)} /></QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole('radio', { name: 'Describe it' }));
  expect(changes.at(-1)).toEqual({ kind: 'premise', premise: '' });
  rerender(
    <QueryClientProvider client={client}><WorldStartPicker value={{ kind: 'premise', premise: '' }} onChange={v => changes.push(v)} /></QueryClientProvider>,
  );
  fireEvent.click(screen.getByRole('button', { name: '1987 territory days' }));
  expect(changes.at(-1)).toEqual({ kind: 'premise', premise: '1987 territory days' });
  rerender(
    <QueryClientProvider client={client}><WorldStartPicker value={{ kind: 'scenario', scenario: '' }} onChange={v => changes.push(v)} /></QueryClientProvider>,
  );
  fireEvent.click(await screen.findByRole('button', { name: /Run the territory/ }));
  expect(changes.at(-1)).toEqual({ kind: 'scenario', scenario: 'territory' });
});
