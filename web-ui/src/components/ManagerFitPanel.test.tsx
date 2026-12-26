// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type ManagerFit } from '../api/client';
import ManagerFitPanel from './ManagerFitPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const pair = {
  manager_id: 'm1', manager_name: 'Heyward', manager_busy: false, wrestler_id: 'b', wrestler_name: 'Brute',
  score: 100, gap: 60, gap_points: 50, alignment_points: 30, archetype_points: 20,
};
const view: ManagerFit = { federation_id: 'f', top: [pair], pairs: [pair] };

it('lists the best pairings with the reasons', async () => {
  vi.spyOn(api, 'getManagerFit').mockResolvedValue(view);
  render(<ManagerFitPanel worldId="w" federationId="f" />);
  const row = await screen.findByTestId('manager-fit-row');
  expect(row.textContent).toContain('Heyward with Brute · 100/100 · talks 60 points better, same alignment, styles suit');
});

it('assigns the manager and reloads', async () => {
  const get = vi.spyOn(api, 'getManagerFit').mockResolvedValue(view);
  const assign = vi.spyOn(api, 'assignManager').mockResolvedValue({});
  const done = vi.fn();
  render(<ManagerFitPanel worldId="w" federationId="f" onAssigned={done} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Assign Heyward to Brute' }));
  await vi.waitFor(() => expect(done).toHaveBeenCalled());
  expect(assign).toHaveBeenCalledWith('w', { manager_id: 'm1', client_wrestler_id: 'b' });
  expect(get).toHaveBeenCalledTimes(2);
});

it('shows nothing when there is no pairing to suggest', async () => {
  const get = vi.spyOn(api, 'getManagerFit').mockResolvedValue({ ...view, top: [], pairs: [] });
  const { container } = render(<ManagerFitPanel worldId="w" federationId="f" />);
  await vi.waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});
