// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Festival } from '../api/client';
import FestivalPanel from './FestivalPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const data: Festival = {
  region: 'Midwest', from: '2026-05-04', to: '2026-05-10', soon: true, on: false, past: [],
  town: [{ promotion: 'Rival', yours: false, booth: true, shows: 1, fans: 4000, best: 3.5, share: 60 }],
  shows: [{ id: 's1', name: 'Tuesday Fights', date: '2026-05-05', there: false, can_move: true }],
  booth: { cost: 10000, seats: 1, taken: false, open: true },
};
const roster = [{ id: 'a', name: 'Ace' }, { id: 'b', name: 'Bolt' }];

it('stays away for most of the year', async () => {
  const get = vi.spyOn(api, 'getFestival').mockResolvedValue({ ...data, soon: false });
  const { container } = render(<FestivalPanel federationId="f" roster={roster} />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('moves a show and takes a booth', async () => {
  vi.spyOn(api, 'getFestival').mockResolvedValue(data);
  const moved = { ...data, shows: [{ ...data.shows[0], there: true, can_move: false }] };
  const move = vi.spyOn(api, 'moveToFestival').mockResolvedValue(moved);
  const booth = vi.spyOn(api, 'takeBooth').mockResolvedValue({ ...moved, booth: { ...data.booth, taken: true } });
  render(<FestivalPanel federationId="f" roster={roster} />);
  expect(await screen.findByText(/60% of the crowd, 4,000 fans so far, best show 3.5★/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Take Tuesday Fights to the festival' }));
  await waitFor(() => expect(move).toHaveBeenCalledWith('f', 's1'));
  expect(await screen.findByText('Tuesday Fights, 2026-05-05, at the festival')).toBeTruthy();
  fireEvent.click(screen.getByLabelText('Ace'));
  expect((screen.getByLabelText('Bolt') as HTMLInputElement).disabled).toBe(true);
  fireEvent.click(screen.getByText('Take the booth'));
  await waitFor(() => expect(booth).toHaveBeenCalledWith('f', ['a']));
  expect(await screen.findByText(/You have a booth/)).toBeTruthy();
});
