// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type ContractRenewal } from '../api/client';
import ContractTalksPanel from './ContractTalksPanel';
import RenewalsPanel from './RenewalsPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const talk: ContractRenewal = {
  id: 'r1', wrestler_id: 'atlas', wrestler_name: 'Atlas Stone', federation_id: 'f', federation_name: 'Iron League',
  status: 'open', current_salary: 2000, ask_salary: 2400, offer_salary: null, counter_salary: null,
  length_weeks: 52, offers_made: 0, offers_left: 3, deadline: '2026-05-01', opened_date: '2026-03-06',
  closed_date: null, outcome: null,
};

it('lists the deals ending soon with the ask and the offers left', async () => {
  vi.spyOn(api, 'getFederationRenewals').mockResolvedValue({ federation_id: 'f', open_count: 1, renewals: [talk] });
  renderWithQuery(<RenewalsPanel federationId="f" dayKey="2026-03-06" />);
  expect(await screen.findByText('Atlas Stone')).toBeDefined();
  expect(screen.getByText(/Asks \$2,400\/week \(now \$2,000\/week\)\. 3 offer\(s\) before they walk\./)).toBeDefined();
  expect(screen.getByText('Deal ends 2026-05-01')).toBeDefined();
});

it('warns when another federation has bid for the wrestler', async () => {
  vi.spyOn(api, 'getFederationRenewals').mockResolvedValue({
    federation_id: 'f', open_count: 1, renewals: [{ ...talk, rival_bid: true }],
  });
  renderWithQuery(<RenewalsPanel federationId="f" dayKey="2026-03-06" />);
  expect(await screen.findByText(/Another federation has made them an offer/)).toBeDefined();
});

it('sends an offer at the amount typed and shows the answer', async () => {
  vi.spyOn(api, 'getFederationRenewals').mockResolvedValue({ federation_id: 'f', open_count: 1, renewals: [talk] });
  const offer = vi.spyOn(api, 'offerRenewal').mockResolvedValue({
    ...talk, status: 'signed', offer_salary: 2400, closed_date: '2026-03-06', outcome: 'Atlas Stone signed for a year.',
  });
  renderWithQuery(<RenewalsPanel federationId="f" />);
  const input = await screen.findByLabelText('Offer per week');
  fireEvent.change(input, { target: { value: '2400' } });
  fireEvent.click(screen.getByRole('button', { name: 'Offer a year' }));
  await waitFor(() => expect(offer).toHaveBeenCalledWith('r1', 2400));
  expect(await screen.findByText(/Atlas Stone: Re-signed on 2026-03-06/)).toBeDefined();
});

it('lets the promoter sign at the counter', async () => {
  vi.spyOn(api, 'getFederationRenewals').mockResolvedValue({
    federation_id: 'f', open_count: 1, renewals: [{ ...talk, status: 'countered', counter_salary: 2600 }],
  });
  const answer = vi.spyOn(api, 'answerRenewal').mockResolvedValue({ ...talk, status: 'signed' });
  renderWithQuery(<RenewalsPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Sign at $2,600/week' }));
  await waitFor(() => expect(answer).toHaveBeenCalledWith('r1', 'accept-counter'));
});

it('says so when no deal is up', async () => {
  vi.spyOn(api, 'getFederationRenewals').mockResolvedValue({ federation_id: 'f', open_count: 0, renewals: [] });
  renderWithQuery(<RenewalsPanel federationId="f" />);
  expect(await screen.findByText('No deals are up for renewal.')).toBeDefined();
});

it('shows a wrestler the offer and lets them counter', async () => {
  vi.spyOn(api, 'getWrestlerRenewal').mockResolvedValue({
    wrestler_id: 'atlas', renewal: { ...talk, status: 'offered', offer_salary: 2100 },
  });
  const counter = vi.spyOn(api, 'counterRenewal').mockResolvedValue({ ...talk, status: 'countered', counter_salary: 2500 });
  renderWithQuery(<ContractTalksPanel wrestlerId="atlas" />);
  expect(await screen.findByText('They offer $2,100/week for 52 weeks.')).toBeDefined();
  fireEvent.change(screen.getByLabelText('Ask for per week'), { target: { value: '2500' } });
  fireEvent.click(screen.getByRole('button', { name: 'Counter' }));
  await waitFor(() => expect(counter).toHaveBeenCalledWith('r1', 2500));
  expect(await screen.findByText('You asked for $2,500/week. Waiting on your promoter.')).toBeDefined();
});

it('shows nothing to a wrestler with no talks open', async () => {
  const get = vi.spyOn(api, 'getWrestlerRenewal').mockResolvedValue({ wrestler_id: 'atlas', renewal: null });
  const { container } = renderWithQuery(<ContractTalksPanel wrestlerId="atlas" />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});

it('shows the market value of each wrestler up for renewal', async () => {
  vi.spyOn(api, 'getFederationRenewals').mockResolvedValue({
    federation_id: 'f', open_count: 1, renewals: [{ ...talk, market_value: {
      index: 63, band: 'Hot property', parts: { popularity: 70, stars: 64, age: 100, demand: 0 } } }],
  });
  renderWithQuery(<RenewalsPanel federationId="f" dayKey="2026-03-06" />);
  expect((await screen.findByTestId('renewal-market-value')).textContent).toBe('Market value 63/100 (Hot property)');
});

it('sends the clauses ticked with the offer', async () => {
  vi.spyOn(api, 'getFederationRenewals').mockResolvedValue({ federation_id: 'f', open_count: 1, renewals: [talk] });
  const offer = vi.spyOn(api, 'offerRenewal').mockResolvedValue({ ...talk, offer_clauses: ['no_trade'] });
  renderWithQuery(<RenewalsPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('checkbox', { name: 'No trades' }));
  fireEvent.click(screen.getByRole('checkbox', { name: 'Creative control' }));
  fireEvent.click(screen.getByRole('button', { name: 'Offer a year' }));
  await waitFor(() => expect(offer).toHaveBeenCalledWith('r1', 2400, undefined, ['no_trade', 'creative_control']));
});

it('says what drives them and what each clause is worth', async () => {
  vi.spyOn(api, 'getFederationRenewals').mockResolvedValue({
    federation_id: 'f', open_count: 1, renewals: [{
      ...talk, drive: { label: 'Legacy', reads: 'A promised title match is worth twice the usual to them.',
        clauses: { creative_control: 8, title_guarantee: 16, no_trade: 8 } },
    }],
  });
  renderWithQuery(<RenewalsPanel federationId="f" />);
  expect((await screen.findByTestId('renewal-drive')).textContent).toMatch(/Driven by: Legacy/);
  expect(screen.getByLabelText('Title match within 90 days (−16%)')).toBeDefined();
});
