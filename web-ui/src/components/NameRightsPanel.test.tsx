// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type NameRights } from '../api/client';
import NameRightsPanel from './NameRightsPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const view: NameRights = {
  days: 14,
  owned: [{ wrestler_id: 'a', name: 'The Reaper', price: 45000, for_sale: true, until: null, works_for: 'Rival', signed_here: false }],
  buyable: [{ wrestler_id: 'b', name: 'Vic Storm', price: 30000 }],
  settle: [{ wrestler_id: 'c', name: 'Danny Voss', price: 20000, owner: 'Rival', for_sale: true, until: '2026-03-18' }],
};

it('stays hidden with nothing to own', async () => {
  const get = vi.spyOn(api, 'getNameRights').mockResolvedValue({ days: 14, owned: [], buyable: [], settle: [] });
  const { container } = render(<NameRightsPanel federationId="f" />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('buys, sells and starts again', async () => {
  vi.spyOn(api, 'getNameRights').mockResolvedValue(view);
  const buy = vi.spyOn(api, 'buyName').mockResolvedValue(view);
  const sale = vi.spyOn(api, 'setNameForSale').mockResolvedValue(view);
  const fresh = vi.spyOn(api, 'newRingName').mockResolvedValue({ ...view, settle: [] });
  const done = vi.fn();
  render(<NameRightsPanel federationId="f" onDone={done} />);
  expect(await screen.findByText(/Rival owns the name Danny Voss. Settle it by 2026-03-18/)).toBeTruthy();

  fireEvent.click(screen.getByRole('checkbox'));
  await waitFor(() => expect(sale).toHaveBeenCalledWith('f', 'a', false));
  await waitFor(() => expect((screen.getByRole('checkbox') as HTMLInputElement).disabled).toBe(false));

  fireEvent.change(screen.getByLabelText('A name to buy'), { target: { value: 'b' } });
  fireEvent.click(screen.getByRole('button', { name: 'Buy it' }));
  await waitFor(() => expect(buy).toHaveBeenCalledWith('f', 'b'));
  await waitFor(() => expect((screen.getByRole('checkbox') as HTMLInputElement).disabled).toBe(false));

  fireEvent.change(screen.getByLabelText('New name for Danny Voss'), { target: { value: ' Dan Vale ' } });
  fireEvent.click(screen.getByRole('button', { name: 'Start again' }));
  await waitFor(() => expect(fresh).toHaveBeenCalledWith('f', 'c', 'Dan Vale'));
  await waitFor(() => expect(screen.queryByText(/owns the name/)).toBeNull());
  expect(done).toHaveBeenCalledTimes(3);
});

it('says why it was refused', async () => {
  vi.spyOn(api, 'getNameRights').mockResolvedValue(view);
  vi.spyOn(api, 'buyName').mockRejectedValue(new Error("The owner won't sell it."));
  render(<NameRightsPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Buy it for $20,000' }));
  expect((await screen.findByRole('alert')).textContent).toBe("The owner won't sell it.");
});
