// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type KayfabePolicy } from '../api/client';
import KayfabePanel from './KayfabePanel';

const view: KayfabePolicy = {
  federation_id: 'f', strictness: 'middle', social: 'guided', worked_shoots: true,
  levels: [{ key: 'middle', label: 'Somewhere between', blurb: 'A fine.' }, { key: 'strict', label: 'Strict', blurb: 'And a suspension.' }],
  social_options: [{ key: 'guided', label: 'Guided', blurb: 'Mostly in character.' }, { key: 'free', label: 'Say what you like', blurb: 'More trouble.' }],
};

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('saves each setting on its own and says what it does', async () => {
  vi.spyOn(api, 'getKayfabe').mockResolvedValue(view);
  const save = vi.spyOn(api, 'setKayfabe').mockImplementation(async (_f, change) => ({ ...view, ...change }));
  render(<KayfabePanel federationId="f" />);
  expect((await screen.findByTestId('kayfabe-level')).textContent).toBe('A fine.');
  fireEvent.change(screen.getByLabelText('How strict the office is'), { target: { value: 'strict' } });
  await vi.waitFor(() => expect(screen.getByTestId('kayfabe-level').textContent).toBe('And a suspension.'));
  expect(save).toHaveBeenLastCalledWith('f', { strictness: 'strict' });
  fireEvent.click(screen.getByRole('checkbox'));
  await vi.waitFor(() => expect(save).toHaveBeenLastCalledWith('f', { worked_shoots: false }));
  await vi.waitFor(() => expect((screen.getByRole('checkbox') as HTMLInputElement).checked).toBe(false));
});
