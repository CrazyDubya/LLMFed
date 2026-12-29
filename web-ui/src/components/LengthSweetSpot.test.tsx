// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import LengthSweetSpot from './LengthSweetSpot';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('suggests a length and books the match for it', async () => {
  const get = vi.spyOn(api, 'getSweetSpot').mockResolvedValue({ minutes: 22, reasons: ['both have the gas tank for a long one'] });
  const use = vi.fn();
  const { rerender } = render(<LengthSweetSpot worldId="w" wrestlerIds={['a', 'b']} minutes={null} onUse={use} />);
  const line = await screen.findByTestId('length-sweet-spot');
  expect(get).toHaveBeenCalledWith('w', ['a', 'b'], expect.anything());
  expect(line.textContent).toContain('Sweet spot: about 22 minutes (both have the gas tank for a long one).');
  fireEvent.click(screen.getByRole('button', { name: 'Book it for 22 min' }));
  expect(use).toHaveBeenCalledWith(22);
  rerender(<LengthSweetSpot worldId="w" wrestlerIds={['a', 'b']} minutes={22} onUse={use} />);
  fireEvent.click(screen.getByRole('button', { name: 'Booking for 22 min' }));
  expect(use).toHaveBeenLastCalledWith(null);
});
