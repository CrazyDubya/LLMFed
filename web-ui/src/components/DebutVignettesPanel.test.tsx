// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type VignetteListing, type VignetteRun } from '../api/client';
import DebutVignettesPanel from './DebutVignettesPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const run = (over: Partial<VignetteRun>): VignetteRun => ({
  id: 'v1', wrestler_id: 'w1', wrestler: 'Nova Reign', started_on: '2026-06-01', weeks: 3, aired: 2,
  anticipation: 44, status: 'running', ended_on: null, pop_gain: null, overdue: false, debut_pop_now: 5, log: [],
  ...over,
});

const listing: VignetteListing = {
  federation_id: 'f', weeks: [1, 6],
  runs: [run({}), run({ id: 'v0', wrestler: 'Old Face', status: 'debuted', ended_on: '2026-05-01', aired: 3, pop_gain: 8 })],
  eligible: [{ wrestler_id: 'w2', name: 'Kai Storm' }],
};

it('shows running vignettes, past debuts, and starts a new run', async () => {
  vi.spyOn(api, 'getVignettes').mockResolvedValue(listing);
  const start = vi.spyOn(api, 'startVignettes').mockResolvedValue(run({ id: 'v2' }));
  render(<DebutVignettesPanel federationId="f" />);
  const row = await screen.findByTestId('vignette-run');
  expect(row.textContent).toContain('Nova Reign');
  expect(row.textContent).toContain('2 of 3 aired, anticipation 44');
  expect(row.textContent).toContain('debut now: +5 popularity');
  expect(screen.getByText('Old Face: debuted 2026-05-01 after 3 vignettes (+8 popularity)')).toBeDefined();
  fireEvent.change(screen.getByLabelText('Who'), { target: { value: 'debut:w2' } });
  fireEvent.change(screen.getByLabelText('Weeks'), { target: { value: '4' } });
  fireEvent.click(screen.getByRole('button', { name: 'Start vignettes' }));
  await waitFor(() => expect(start).toHaveBeenCalledWith('f', 'w2', 4, 'debut'));
});

it('starts return vignettes for an injured star and labels the run', async () => {
  vi.spyOn(api, 'getVignettes').mockResolvedValue({
    ...listing, runs: [run({ kind: 'return', overdue: true, aired: 4 })],
    returning: [{ wrestler_id: 'w9', name: 'Big Ace', back_on: '2026-07-01' }],
  });
  const start = vi.spyOn(api, 'startVignettes').mockResolvedValue(run({ id: 'v3', kind: 'return' }));
  render(<DebutVignettesPanel federationId="f" />);
  const row = await screen.findByTestId('vignette-run');
  expect(row.textContent).toContain('return');
  expect(row.textContent).toContain('overdue: bring them back soon');
  expect(row.textContent).toContain('back now: +5 popularity');
  expect(screen.getByRole('option', { name: 'Big Ace (due back 2026-07-01)' })).toBeDefined();
  fireEvent.change(screen.getByLabelText('Who'), { target: { value: 'return:w9' } });
  fireEvent.click(screen.getByRole('button', { name: 'Start vignettes' }));
  await waitFor(() => expect(start).toHaveBeenCalledWith('f', 'w9', 3, 'return'));
});

it('calls off a run', async () => {
  vi.spyOn(api, 'getVignettes').mockResolvedValue(listing);
  const off = vi.spyOn(api, 'cancelVignettes').mockResolvedValue(run({ status: 'canceled' }));
  render(<DebutVignettesPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Call off' }));
  await waitFor(() => expect(off).toHaveBeenCalledWith('v1'));
});

it('marks an overdue tease', async () => {
  vi.spyOn(api, 'getVignettes').mockResolvedValue({ ...listing, runs: [run({ overdue: true, aired: 4 })] });
  render(<DebutVignettesPanel federationId="f" />);
  expect((await screen.findByTestId('vignette-run')).textContent).toContain('overdue: debut them soon');
});
