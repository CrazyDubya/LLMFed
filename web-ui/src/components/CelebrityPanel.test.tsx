// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type CelebrityOptions } from '../api/client';
import CelebrityPanel from './CelebrityPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const options: CelebrityOptions = {
  show_id: 's', booked: null, fatigued: false,
  roles: [{ key: 'ringside', label: 'Sitting ringside' }, { key: 'involved', label: 'Involved in the main event' }],
  pool: [
    { key: 'mina_vale', name: 'Mina Vale', known_for: 'pop singer', fame: 5, fee: 55000, athlete: false, risk: 0.1 },
    { key: 'sunny_park', name: 'Sunny Park', known_for: 'video game streamer', fame: 2, fee: 6000, athlete: false, risk: 0.1 },
  ],
};

it('books a celebrity in a role and shows the fee on the button', async () => {
  vi.spyOn(api, 'getCelebrityOptions').mockResolvedValue(options);
  const book = vi.spyOn(api, 'bookCelebrity').mockResolvedValue({} as never);
  render(<CelebrityPanel showId="s" />);
  fireEvent.change(await screen.findByLabelText('Who'), { target: { value: 'mina_vale' } });
  fireEvent.change(screen.getByLabelText('Role'), { target: { value: 'involved' } });
  fireEvent.click(screen.getByRole('button', { name: 'Book for $55,000' }));
  await waitFor(() => expect(book).toHaveBeenCalledWith('s', 'mina_vale', 'involved'));
});

it('shows who is booked and calls them off', async () => {
  vi.spyOn(api, 'getCelebrityOptions').mockResolvedValue({
    ...options, booked: { id: 'c1', show_id: 's', celebrity: 'sunny_park', name: 'Sunny Park', known_for: 'video game streamer',
      role: 'ringside', role_label: 'Sitting ringside', fee: 6000, status: 'booked', outcome: null },
  });
  const off = vi.spyOn(api, 'cancelCelebrity').mockResolvedValue({} as never);
  render(<CelebrityPanel showId="s" />);
  expect((await screen.findByTestId('celebrity-booked')).textContent).toContain('Sunny Park(video game streamer), sitting ringside, fee $6,000');
  fireEvent.click(screen.getByRole('button', { name: 'Call off' }));
  await waitFor(() => expect(off).toHaveBeenCalledWith('s'));
});

it('warns when fans have seen too many celebrities', async () => {
  vi.spyOn(api, 'getCelebrityOptions').mockResolvedValue({ ...options, fatigued: true });
  render(<CelebrityPanel showId="s" />);
  expect(await screen.findByText(/pull half as much/)).toBeDefined();
});
