// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Sandbox } from '../api/client';
import SandboxPanel from './SandboxPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const off: Sandbox = { since: null, why_not: null, stats: ['power', 'mic_skill'], promotions: [], wrestlers: [] };
const on: Sandbox = { ...off, since: '2026-03-02', promotions: [{ id: 'red', name: 'Red', budget: 500, prestige: 40 }],
  wrestlers: [{ id: 'a', name: 'Ana', popularity: 50, morale: 60, condition: 100, injured: false, contract_ends: '2026-09-01', stats: { power: 40, mic_skill: 30 } }] };

it('asks twice before it changes the world for good', async () => {
  vi.spyOn(api, 'getSandbox').mockResolvedValue(off);
  const start = vi.spyOn(api, 'sandboxOn').mockResolvedValue(on);
  render(<SandboxPanel worldId="w" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Turn on the sandbox' }));
  expect(start).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Make it a sandbox' }));
  expect(await screen.findByText(/A sandbox since 2026-03-02/)).toBeDefined();
});

it('sets money, skills and an injury', async () => {
  vi.spyOn(api, 'getSandbox').mockResolvedValue(on);
  const promotion = vi.spyOn(api, 'sandboxPromotion').mockResolvedValue(on);
  const wrestler = vi.spyOn(api, 'sandboxWrestler').mockResolvedValue(on);
  render(<SandboxPanel worldId="w" />);
  fireEvent.change(await screen.findByLabelText('What to change'), { target: { value: 'p:red' } });
  fireEvent.change(screen.getByLabelText(/Money/), { target: { value: '9000' } });
  fireEvent.click(screen.getByRole('button', { name: 'Set it' }));
  await waitFor(() => expect(promotion).toHaveBeenCalledWith('w', 'red', { budget: 9000, prestige: 40 }));
  fireEvent.change(screen.getByLabelText('What to change'), { target: { value: 'w:a' } });
  fireEvent.change(screen.getByLabelText('mic skill'), { target: { value: '88' } });
  fireEvent.change(screen.getByLabelText(/Put out hurt/), { target: { value: '4' } });
  fireEvent.click(screen.getByRole('button', { name: 'Change Ana' }));
  await waitFor(() => expect(wrestler).toHaveBeenCalledWith('w', 'a', {
    popularity: 50, morale: 60, condition: 100, stats: { power: 40, mic_skill: 88 }, injured_weeks: 4, contract_ends: undefined }));
});

it('stays out of a world that cannot be one', async () => {
  vi.spyOn(api, 'getSandbox').mockResolvedValue({ ...off, why_not: 'Other people can play in this world.' });
  const { container } = render(<SandboxPanel worldId="w" />);
  await waitFor(() => expect(container.textContent).toBe(''));
});
