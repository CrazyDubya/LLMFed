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

it('books one to wrestle once a partner is picked, and follows the training', async () => {
  const roles = [...options.roles, { key: 'wrestles', label: 'Wrestling in a match' }];
  const get = vi.spyOn(api, 'getCelebrityOptions').mockResolvedValue({ ...options, roles, train_days: 30, min_train_days: 14 });
  const book = vi.spyOn(api, 'bookCelebrity').mockResolvedValue({} as never);
  render(<CelebrityPanel showId="s" roster={[{ id: 'ada', name: 'Ada' }]} />);
  fireEvent.change(await screen.findByLabelText('Who'), { target: { value: 'sunny_park' } });
  fireEvent.change(screen.getByLabelText('Role'), { target: { value: 'wrestles' } });
  const button = screen.getByRole('button', { name: 'Book for $12,000' }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Teams with'), { target: { value: 'ada' } });
  get.mockResolvedValue({ ...options, booked: { id: 'x', show_id: 's', celebrity: 'sunny_park', name: 'Sunny Park',
    known_for: 'video game streamer', role: 'wrestles', role_label: 'Wrestling in a match', fee: 12000, status: 'booked',
    outcome: null, training: { partner: 'Ada', now: 15, by_show: 45, match_booked: false, risk: 0.43 } } });
  fireEvent.click(button);
  await waitFor(() => expect(book).toHaveBeenCalledWith('s', 'sunny_park', 'wrestles', { partner_id: 'ada' }));
  expect((await screen.findByTestId('celebrity-training')).textContent).toMatch(/45\/100 by the show, and a 43% chance.*Book Ada alone/);
});
