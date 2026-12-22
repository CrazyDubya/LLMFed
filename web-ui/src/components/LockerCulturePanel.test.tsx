// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import LockerCulturePanel from './LockerCulturePanel';

const options = [
  { key: 'balanced', label: 'Balanced', blurb: 'No house rules beyond the usual.', incidents: 1, morale: 0, show_lift: 0 },
  { key: 'strict', label: 'Strict', blurb: 'Fewer incidents and crisper shows.', incidents: 0.6, morale: -1, show_lift: 0.1 },
];

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('shows the culture and saves a new one', async () => {
  vi.spyOn(api, 'getLockerCulture').mockResolvedValue({ federation_id: 'f', culture: 'balanced', options });
  const save = vi.spyOn(api, 'setLockerCulture').mockResolvedValue({ federation_id: 'f', culture: 'strict', options });
  render(<LockerCulturePanel federationId="f" />);
  expect((await screen.findByTestId('culture-blurb')).textContent).toBe('No house rules beyond the usual.');
  fireEvent.change(screen.getByLabelText('How the back is run'), { target: { value: 'strict' } });
  await vi.waitFor(() => expect(save).toHaveBeenCalledWith('f', 'strict'));
  expect((await screen.findByTestId('culture-blurb')).textContent).toBe('Fewer incidents and crisper shows.');
});

it('shows the refusal when saving fails', async () => {
  vi.spyOn(api, 'getLockerCulture').mockResolvedValue({ federation_id: 'f', culture: 'balanced', options });
  vi.spyOn(api, 'setLockerCulture').mockRejectedValue(new Error('Pick one of: balanced, strict.'));
  render(<LockerCulturePanel federationId="f" />);
  fireEvent.change(await screen.findByLabelText('How the back is run'), { target: { value: 'strict' } });
  expect((await screen.findByRole('alert')).textContent).toContain('Pick one of');
});
