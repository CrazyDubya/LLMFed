// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type BenefitView } from '../api/client';
import BenefitPanel from './BenefitPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const open: BenefitView = { benefit: null, possible: true, wait_until: null, hurt: [{ id: 'a', name: 'Ana' }], causes: [{ id: 'gym', label: 'the gym' }] };

it('gives the gate to somebody and can take it back', async () => {
  vi.spyOn(api, 'getBenefit').mockResolvedValue(open);
  const plan = vi.spyOn(api, 'planBenefit').mockResolvedValue({ ...open, benefit: { for: 'Ana', given: null } });
  const drop = vi.spyOn(api, 'dropBenefit').mockResolvedValue(open);
  render(<BenefitPanel showId="s" />);
  fireEvent.change(await screen.findByLabelText("Who it's for"), { target: { value: 'wrestler:a' } });
  fireEvent.click(screen.getByRole('button', { name: 'Give the gate away' }));
  expect(await screen.findByText('The gate goes to Ana.')).toBeDefined();
  expect(plan).toHaveBeenCalledWith('s', { wrestler_id: 'a' });
  fireEvent.click(screen.getByRole('button', { name: 'Make it an ordinary show' }));
  await screen.findByLabelText("Who it's for");
  expect(drop).toHaveBeenCalledWith('s');
});

it('says when it is too soon', async () => {
  vi.spyOn(api, 'getBenefit').mockResolvedValue({ ...open, wait_until: '2026-06-01' });
  render(<BenefitPanel showId="s" />);
  expect(await screen.findByText(/from 2026-06-01/)).toBeDefined();
});
