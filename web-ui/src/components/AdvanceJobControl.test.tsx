// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type AdvanceJob } from '../api/client';
import { createWorldEventStore } from '../hooks/useWorldSocket';
import AdvanceJobControl from './AdvanceJobControl';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const job = (over: Partial<AdvanceJob> = {}): AdvanceJob => ({
  id: 'job', world_id: 'w', started_by: 'me', status: 'running', days_total: 4, days_done: 0,
  until: 'next_ppv', ppv_name: 'Summer Siege', start_date: '2026-01-01', target_date: '2026-01-05',
  game_date: '2026-01-01', stop_requested: false, error: null, started_at: 'now', finished_at: null,
  ...over,
});

it('starts an advance to the next PPV and follows its progress from the feed', async () => {
  vi.spyOn(api, 'getAdvance').mockResolvedValue(null);
  const start = vi.spyOn(api, 'startAdvance').mockResolvedValue(job());
  const { rerender } = render(<AdvanceJobControl worldId="w" events={[]} />);

  fireEvent.click(screen.getByRole('button', { name: 'To next PPV' }));
  expect(await screen.findByText('Advancing to Summer Siege: day 0 of 4')).toBeDefined();
  expect(start).toHaveBeenCalledWith('w', { until: 'next_ppv' });

  rerender(<AdvanceJobControl worldId="w" events={[{ type: 'advance', job: job({ days_done: 2 }) }]} />);
  expect(screen.getByText('Advancing to Summer Siege: day 2 of 4')).toBeDefined();

  rerender(<AdvanceJobControl worldId="w" events={[{ type: 'advance', job: job({ days_done: 4, status: 'done' }) }]} />);
  expect(screen.getByText('Summer Siege is tomorrow. Its card is open to book.')).toBeDefined();
  expect(screen.getByRole('button', { name: 'To next PPV' })).toBeDefined();
});

it('stops a running advance', async () => {
  vi.spyOn(api, 'getAdvance').mockResolvedValue(job({ days_done: 1 }));
  const stop = vi.spyOn(api, 'stopAdvance').mockResolvedValue(job({ days_done: 1, stop_requested: true }));
  render(<AdvanceJobControl worldId="w" events={[]} />);

  fireEvent.click(await screen.findByRole('button', { name: 'Stop' }));
  expect(await screen.findByRole('button', { name: 'Stopping...' })).toBeDefined();
  expect(stop).toHaveBeenCalledWith('w');
});

it('says why an advance could not start', async () => {
  vi.spyOn(api, 'getAdvance').mockResolvedValue(null);
  vi.spyOn(api, 'startAdvance').mockRejectedValue(new Error('You have no PPV coming up.'));
  render(<AdvanceJobControl worldId="w" events={[]} />);

  fireEvent.click(screen.getByRole('button', { name: 'To next PPV' }));
  expect((await screen.findByRole('alert')).textContent).toBe('You have no PPV coming up.');
});

it('subscribes to eventStore, ignores other worlds, and prevents progress regression', async () => {
  vi.spyOn(api, 'getAdvance').mockResolvedValue(null);
  const store = createWorldEventStore('w');
  render(<AdvanceJobControl worldId="w" eventStore={store} />);

  act(() => {
    store.push('w', { type: 'advance', job: job({ world_id: 'other-world', days_done: 3 }) });
  });
  expect(screen.queryByText(/Advancing to Summer Siege/)).toBeNull();

  act(() => {
    store.push('w', { type: 'advance', job: job({ days_done: 3 }) });
  });
  expect(screen.getByText('Advancing to Summer Siege: day 3 of 4')).toBeDefined();

  // Out-of-order older progress must not regress
  act(() => {
    store.push('w', { type: 'advance', job: job({ days_done: 1 }) });
  });
  expect(screen.getByText('Advancing to Summer Siege: day 3 of 4')).toBeDefined();
});
