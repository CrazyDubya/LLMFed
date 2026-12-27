// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import NeedsYouPanel from './NeedsYouPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it('lists what waits on you with a button to the screen for each', async () => {
  vi.spyOn(api, 'getNeedsYou').mockResolvedValue({
    items: [
      { kind: 'next_show', text: 'Monday Brawl on 2026-01-06 has nothing booked yet.', screen: 'shows', due: '2026-01-06' },
      { kind: 'requests', text: '2 Locker Room requests waiting for your answer.', screen: 'lockerroom', due: null },
      { kind: 'odd', text: 'Something from a newer server.', screen: 'nowhere', due: null },
    ],
    more: 2,
  });
  const onOpen = vi.fn();
  render(<NeedsYouPanel worldId="w" onOpen={onOpen} />);
  expect(await screen.findByText('Monday Brawl on 2026-01-06 has nothing booked yet.')).toBeTruthy();
  expect(screen.getByRole('heading', { name: /What needs you/ }).textContent).toContain('5');
  fireEvent.click(screen.getByRole('button', { name: 'Open Shows' }));
  expect(onOpen).toHaveBeenCalledWith('shows');
  fireEvent.click(screen.getByRole('button', { name: 'Open Locker Room' }));
  expect(onOpen).toHaveBeenCalledWith('lockerroom');
  expect(screen.getByText('Something from a newer server.')).toBeTruthy();
  expect(screen.getAllByRole('button')).toHaveLength(2); // no button to a screen this app doesn't have
  expect(screen.getByText('And 2 more.')).toBeTruthy();
});

it('says so when nothing is waiting', async () => {
  vi.spyOn(api, 'getNeedsYou').mockResolvedValue({ items: [], more: 0 });
  render(<NeedsYouPanel worldId="w" onOpen={vi.fn()} />);
  expect(await screen.findByText(/Nothing is waiting on you right now/)).toBeTruthy();
});

it('shows an error when the list cannot load', async () => {
  vi.spyOn(api, 'getNeedsYou').mockRejectedValue(new Error('offline'));
  render(<NeedsYouPanel worldId="w" onOpen={vi.fn()} />);
  expect((await screen.findByRole('alert')).textContent).toContain('offline');
});
