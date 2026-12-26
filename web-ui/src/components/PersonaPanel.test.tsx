// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type PromoterPersona } from '../api/client';
import PersonaPanel from './PersonaPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const option = (key: string, label: string) => ({ key, label, blurb: `${label} blurb`, rivals: `${label} rivals`, wrestlers: 'w', press: 'p' });
const view: PromoterPersona = { federation_id: 'f', style: null, name: '', since: null, can_change_from: null, like_minded: [],
  options: [option('shark', 'Shark'), option('showman', 'Showman')] };

it('shows what a persona changes before you pick it, then locks it for a season', async () => {
  vi.spyOn(api, 'getPersona').mockResolvedValue(view);
  const set = vi.spyOn(api, 'setPersona').mockResolvedValue({ ...view, style: 'shark', name: 'Boss', can_change_from: '2026-05-31', like_minded: ['Rex Gold'] });
  render(<PersonaPanel federationId="f" />);
  const save = await screen.findByRole('button', { name: 'Save' }) as HTMLButtonElement;
  expect(save.disabled).toBe(true);
  fireEvent.click(screen.getByLabelText(/^Shark/));
  expect(screen.getByText('Shark rivals')).toBeDefined();
  fireEvent.change(screen.getByLabelText(/What the press calls you/), { target: { value: 'Boss' } });
  fireEvent.click(save);
  expect(await screen.findByText(/Yours can change from 2026-05-31/)).toBeDefined();
  expect(set).toHaveBeenCalledWith('f', 'shark', 'Boss');
  expect((screen.getByLabelText(/^Showman/) as HTMLInputElement).disabled).toBe(true);
  expect(screen.getByText('Rex Gold')).toBeDefined();
});
