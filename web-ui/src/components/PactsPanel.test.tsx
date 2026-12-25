// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type PactsView, type PromotionPact } from '../api/client';
import PactsPanel from './PactsPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const person = (id: string, weeks = 8) => ({ wrestler_id: id, name: id.toUpperCase(), contract_end_date: null, max_loan_weeks: weeks });
const view: PactsView = { federation_id: 'f', bet_weeks: 4, loan_weeks: 4, price: { min: 10000, max: 1000000, suggested: 100000 }, trophies: 0,
  dares: [{ key: 'rating', title: 'Average rating', min: 1, max: 5, suggested: 3.6 }, { key: 'money', title: 'Budget', min: 1000, max: 9000000, suggested: 250000 }], average: 3.2, pacts: [], roster: [person('ace'), person('short', 2)],
  partners: [{ federation_id: 'nxt', name: 'NXT', is_ai: false, average: null, roster: [person('bo')] }] };
const pact: PromotionPact = { id: 'p', kind: 'bet', price: null, target: null, measure: null, goal: null, status: 'active', with: 'NXT', yours: true, stake: 'star', your_star: 'ACE', their_star: 'BO',
  respond_by: '2026-03-09', starts_on: '2026-03-03', ends_on: '2026-03-31', standing: { you: 3.5, them: null }, won: null, outcome: null };

it('offers a star against a star and shows how the bet stands', async () => {
  vi.spyOn(api, 'getPacts').mockResolvedValue(view);
  const offer = vi.spyOn(api, 'offerPact').mockResolvedValue({ ...view, pacts: [pact] });
  render(<PactsPanel federationId="f" />);
  fireEvent.change(await screen.findByLabelText('With'), { target: { value: 'nxt' } });
  fireEvent.change(screen.getByLabelText('The loser'), { target: { value: 'star' } });
  const button = screen.getByRole('button', { name: 'Offer the bet' }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  expect(screen.queryByRole('option', { name: 'SHORT' })).toBeNull();
  fireEvent.change(screen.getByLabelText('You put up'), { target: { value: 'ace' } });
  fireEvent.change(screen.getByLabelText('They put up'), { target: { value: 'bo' } });
  fireEvent.click(button);
  expect(await screen.findByText('So far: you 3.50★, them no shows yet.')).toBeDefined();
  expect(offer).toHaveBeenCalledWith('f', { pact_kind: 'bet', partner_federation_id: 'nxt', stake: 'star', mine: 'ace', theirs: 'bo' });
});

it('lets you answer an offer', async () => {
  vi.spyOn(api, 'getPacts').mockResolvedValue({ ...view, pacts: [{ ...pact, status: 'proposed', yours: false, stake: 'dark', standing: null }] });
  const answer = vi.spyOn(api, 'answerPact').mockResolvedValue({ ...view, pacts: [{ ...pact, status: 'settled', standing: null, won: false, outcome: 'NXT won the bet.' }] });
  render(<PactsPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Take the bet' }));
  expect(await screen.findByText('NXT won the bet.')).toBeDefined();
  expect(answer).toHaveBeenCalledWith('f', 'p', true);
});

it('offers a no-poach pact with a price', async () => {
  vi.spyOn(api, 'getPacts').mockResolvedValue(view);
  const offer = vi.spyOn(api, 'offerPact').mockResolvedValue({ ...view, pacts: [{ ...pact, kind: 'no_poach', price: 250000, stake: null, standing: null }] });
  render(<PactsPanel federationId="f" />);
  fireEvent.change(await screen.findByLabelText('What'), { target: { value: 'no_poach' } });
  expect(screen.queryByLabelText('The loser')).toBeNull();
  fireEvent.change(screen.getByLabelText('With'), { target: { value: 'nxt' } });
  fireEvent.change(screen.getByLabelText('What breaking it costs'), { target: { value: '5' } });
  const button = screen.getByRole('button', { name: 'Offer the pact' }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('What breaking it costs'), { target: { value: '250000' } });
  fireEvent.click(button);
  expect(await screen.findByText(/no poaching, \$250,000 to break it/)).toBeDefined();
  expect(offer).toHaveBeenCalledWith('f', { pact_kind: 'no_poach', partner_federation_id: 'nxt', price: 250000 });
});

it('dares someone to a target and keeps their money private', async () => {
  vi.spyOn(api, 'getPacts').mockResolvedValue({ ...view, trophies: 2 });
  const offer = vi.spyOn(api, 'offerPact').mockResolvedValue({ ...view, pacts: [{ ...pact, kind: 'dare', measure: 'money', goal: 250000,
    target: 'grow the budget by $250,000', stake: null, standing: { you: -1200, them: null } }] });
  render(<PactsPanel federationId="f" />);
  fireEvent.change(await screen.findByLabelText('What'), { target: { value: 'dare' } });
  expect(screen.getByText('Dares won: 2')).toBeDefined();
  fireEvent.change(screen.getByLabelText('With'), { target: { value: 'nxt' } });
  fireEvent.change(screen.getByLabelText('The target'), { target: { value: 'money' } });
  fireEvent.click(screen.getByRole('button', { name: 'Send the dare' }));
  expect(await screen.findByText('So far: you -$1,200, them private.')).toBeDefined();
  expect(offer).toHaveBeenCalledWith('f', { pact_kind: 'dare', partner_federation_id: 'nxt', measure: 'money', goal: 250000 });
});
