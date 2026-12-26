// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Rings } from '../api/client';
import RingPanel from './RingPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const ring = (id: string, label: string) => ({ id, label, about: 'About it.', helps: ['Ana'], hurts: ['Bo'], better_for: id === 'standard' ? 0 : 2, worse_for: id === 'standard' ? 0 : 1 });
const rings: Rings = { ring: 'standard', cost: 10000, roster: 5, again: null, rings: [ring('standard', 'Standard ring'), ring('small', 'Small ring')] };

it('switches rings and then makes you wait', async () => {
  vi.spyOn(api, 'getRings').mockResolvedValue(rings);
  const choose = vi.spyOn(api, 'chooseRing').mockResolvedValue({ ...rings, ring: 'small', again: '2026-06-01' });
  render(<RingPanel federationId="f" />);
  expect(await screen.findByText(/Better for 2 of your 5, most of all Ana/)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Switch to the small ring' }));
  await waitFor(() => expect((screen.getByRole('button', { name: 'Switch to the standard ring' }) as HTMLButtonElement).disabled).toBe(true));
  expect(choose).toHaveBeenCalledWith('f', 'small');
  expect(screen.getByText(/from 2026-06-01/)).toBeDefined();
});
