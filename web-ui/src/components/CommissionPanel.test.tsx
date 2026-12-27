// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Commission } from '../api/client';
import CommissionPanel from './CommissionPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const data: Commission = {
  region: 'Northeast', doctor: false, doctor_cost: 1500, wants_doctor: true, warned: true, strikes: 1, strikes_most: 3, fine: 5000,
  banned_until: null, buy_back: null,
  rules: [{ key: 'doctor', text: 'A doctor has to be at ringside.', broken: "There's no doctor." }, { key: 'hardcore', text: 'No hardcore matches.', broken: null }],
};

it('stays away where there are no rules', async () => {
  const get = vi.spyOn(api, 'getCommission').mockResolvedValue({ ...data, rules: [] });
  const { container } = render(<CommissionPanel showId="s" cardKey="" />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('warns about the card and hires the doctor', async () => {
  vi.spyOn(api, 'getCommission').mockResolvedValue(data);
  const hire = vi.spyOn(api, 'setShowDoctor').mockResolvedValue({ ...data, doctor: true, rules: data.rules.map(r => ({ ...r, broken: null })) });
  render(<CommissionPanel showId="s" cardKey="" />);
  expect(await screen.findByText(/This card would cost \$5,000 in fines/)).toBeTruthy();
  fireEvent.click(screen.getByRole('checkbox'));
  await waitFor(() => expect(hire).toHaveBeenCalledWith('s', true));
  await waitFor(() => expect(screen.queryByText(/This card breaks it/)).toBeNull());
  expect(screen.getByText(/1 of 3 strikes this year/)).toBeTruthy();
});

it('buys a licence back', async () => {
  vi.spyOn(api, 'getCommission').mockResolvedValue({ ...data, banned_until: '2026-05-15', buy_back: { cost: 20000, from: '2026-04-15' } });
  const buy = vi.spyOn(api, 'buyBackLicence').mockRejectedValue(new Error("The commission won't hear from you until 2026-04-15."));
  render(<CommissionPanel showId="s" cardKey="" />);
  fireEvent.click(await screen.findByRole('button', { name: /Buy the licence back for \$20,000/ }));
  await waitFor(() => expect(buy).toHaveBeenCalledWith('s'));
  expect((await screen.findByRole('alert')).textContent).toMatch(/won't hear from you/);
});
