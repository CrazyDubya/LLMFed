// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { api, type FederationDeals, type PromoterDeal } from '../api/client';
import DealsPanel, { describeDeal } from './DealsPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const loan: PromoterDeal = {
  id: 'd1', kind: 'loan', status: 'proposed',
  proposer: { federation_id: 'away', name: 'AWAY' }, partner: { federation_id: 'home', name: 'HOME' },
  you_proposed: false, can_answer: true, can_withdraw: false,
  proposed_on: '2026-04-01', respond_by: '2026-04-08', decided_on: null, starts_on: null, ends_on: null, outcome: null,
  loan: {
    wrestler: { wrestler_id: 'ace', name: 'Ace' }, lender_federation_id: 'home', borrower_federation_id: 'away',
    weeks: 3, fee: 5000, salary_weekly: 4000,
  },
};

const data: FederationDeals = {
  federation_id: 'home', game_date: '2026-04-01',
  limits: { min_loan_weeks: 1, max_loan_weeks: 8, max_trade_each: 3, respond_days: 7 },
  roster: [{ wrestler_id: 'ace', name: 'Ace', contract_end_date: '2027-01-01', max_loan_weeks: 8 }],
  partners: [{
    federation_id: 'away', name: 'AWAY',
    roster: [{ wrestler_id: 'bo', name: 'Bo', contract_end_date: '2026-05-01', max_loan_weeks: 4 }],
  }],
  deals: [loan],
  waiting_on_you: 1,
};

it('shows nothing in a world without another promotion', async () => {
  const load = vi.spyOn(api, 'getFederationDeals').mockResolvedValue({ ...data, partners: [], deals: [] });
  const { container } = renderWithQuery(<DealsPanel federationId="home" />);
  await waitFor(() => expect(load).toHaveBeenCalled());
  await waitFor(() => expect(container.innerHTML).toBe(''));
});

it('describes a loan offered to you and accepts it', async () => {
  vi.spyOn(api, 'getFederationDeals').mockResolvedValue(data);
  const answer = vi.spyOn(api, 'answerDeal').mockResolvedValue({ ...loan, status: 'active' });
  renderWithQuery(<DealsPanel federationId="home" />);
  expect(await screen.findByText('Loan from AWAY')).toBeDefined();
  expect(screen.getByText('Ace on loan to AWAY for 3 weeks. AWAY pays their $4,000/week salary plus a $5,000 fee.'))
    .toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Accept' }));
  await waitFor(() => expect(answer).toHaveBeenCalledWith('d1', 'accept'));
});

it('describes a trade from either side', () => {
  const trade: PromoterDeal = {
    ...loan, kind: 'trade', loan: undefined,
    trade: {
      give: [{ wrestler_id: 'bo', name: 'Bo', salary_weekly: 2000 }],
      get: [{ wrestler_id: 'ace', name: 'Ace', salary_weekly: 4000 }],
      cash: 10000,
    },
  };
  expect(describeDeal(trade, 'away')).toBe('You give Bo ($2,000/week). You get Ace ($4,000/week). You pay $10,000.');
  expect(describeDeal(trade, 'home')).toBe('You give Ace ($4,000/week). You get Bo ($2,000/week). You receive $10,000.');
});

it('asks to borrow a wrestler within their contract', async () => {
  vi.spyOn(api, 'getFederationDeals').mockResolvedValue({ ...data, deals: [] });
  const propose = vi.spyOn(api, 'proposeDeal').mockResolvedValue(loan);
  renderWithQuery(<DealsPanel federationId="home" />);
  fireEvent.click(await screen.findByLabelText('Borrow one of theirs'));
  fireEvent.change(screen.getByLabelText('Wrestler'), { target: { value: 'bo' } });
  expect(screen.getByText('Their contract allows 4 weeks at most.')).toBeDefined();
  fireEvent.change(screen.getByLabelText('Weeks'), { target: { value: '4' } });
  fireEvent.change(screen.getByLabelText('Loan fee'), { target: { value: '1500' } });
  fireEvent.click(screen.getByRole('button', { name: 'Send offer' }));
  await waitFor(() => expect(propose).toHaveBeenCalledWith('home', {
    kind: 'loan', partner_federation_id: 'away', loan: { wrestler_id: 'bo', weeks: 4, fee: 1500 },
  }));
});

it('offers a trade with cash from the other side', async () => {
  vi.spyOn(api, 'getFederationDeals').mockResolvedValue({ ...data, deals: [] });
  const propose = vi.spyOn(api, 'proposeDeal').mockResolvedValue(loan);
  renderWithQuery(<DealsPanel federationId="home" />);
  fireEvent.click(await screen.findByLabelText('Trade'));
  fireEvent.click(screen.getByLabelText(/^Ace until/));
  fireEvent.click(screen.getByLabelText(/^Bo until/));
  fireEvent.change(screen.getByLabelText('Cash'), { target: { value: '2000' } });
  fireEvent.change(screen.getByLabelText('Who pays the cash'), { target: { value: 'them' } });
  fireEvent.click(screen.getByRole('button', { name: 'Send offer' }));
  await waitFor(() => expect(propose).toHaveBeenCalledWith('home', {
    kind: 'trade', partner_federation_id: 'away',
    trade: { give_wrestler_ids: ['ace'], get_wrestler_ids: ['bo'], cash: -2000 },
  }));
});

const supershow: PromoterDeal = {
  ...loan, id: 'd9', kind: 'supershow', status: 'active', loan: undefined, you_proposed: false, can_answer: false,
  proposer: { federation_id: 'away', name: 'AWAY' }, partner: { federation_id: 'home', name: 'HOME' },
  ends_on: '2026-04-10',
  supershow: {
    show_id: 'big', show_name: 'Big Night', show_date: '2026-04-10', host_federation_id: 'away',
    guest_federation_id: 'home', guest_share: 40, segments_each: 3, gate: null, guest_cut: null, you_host: false,
  },
};

it('describes a joint supershow and links the guest to their half of the card', async () => {
  vi.spyOn(api, 'getFederationDeals').mockResolvedValue({ ...data, deals: [supershow] });
  renderWithQuery(<MemoryRouter><DealsPanel federationId="home" /></MemoryRouter>);
  expect(await screen.findByText('Joint supershow from AWAY')).toBeDefined();
  expect(screen.getByText(
    'Joint supershow: Big Night on 2026-04-10, AWAY hosts. Each side books 3 segments, and you get 40% of the gate.',
  )).toBeDefined();
  const link = screen.getByRole('link', { name: 'Book your half of Big Night' });
  expect(link.getAttribute('href')).toBe('/show/big/book');
  const settled = { ...supershow.supershow!, gate: 50000, guest_cut: 20000, you_host: true };
  expect(describeDeal({ ...supershow, supershow: settled }, 'away')).toBe(
    'Joint supershow: Big Night on 2026-04-10, you host. Each side books 3 segments, and 40% of the gate goes to '
    + 'HOME. The gate was $50,000, so $20,000 went to the guest.',
  );
});

it('invites another promoter to co-promote one of your shows', async () => {
  vi.spyOn(api, 'getFederationDeals').mockResolvedValue({
    ...data, deals: [], shows: [{ show_id: 'big', name: 'Big Night', game_date: '2026-04-10', segments_booked: 0 }],
  });
  const propose = vi.spyOn(api, 'proposeDeal').mockResolvedValue(supershow);
  renderWithQuery(<DealsPanel federationId="home" />);
  fireEvent.click(await screen.findByLabelText('Joint supershow'));
  const send = screen.getByRole('button', { name: 'Send offer' }) as HTMLButtonElement;
  expect(send.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Your show'), { target: { value: 'big' } });
  fireEvent.change(screen.getByLabelText('Their share of the gate (%)'), { target: { value: '45' } });
  fireEvent.click(send);
  await waitFor(() => expect(propose).toHaveBeenCalledWith('home', {
    kind: 'supershow', partner_federation_id: 'away',
    supershow: { show_id: 'big', guest_share: 45, segments_each: 4 },
  }));
});

it('shows an AI promotion\'s answer and keeps your picks when they say no', async () => {
  const ai = { ...data, partners: [{ ...data.partners[0], is_ai: true }], deals: [] };
  vi.spyOn(api, 'getFederationDeals').mockResolvedValue(ai);
  const send = vi.spyOn(api, 'proposeDeal').mockResolvedValue({
    ...loan, status: 'declined', you_proposed: true, with_ai: true, outcome: 'You\'re not serious.',
  });
  renderWithQuery(<DealsPanel federationId="home" />);
  expect(await screen.findByRole('option', { name: 'AWAY (AI)' })).toBeDefined();
  fireEvent.change(screen.getByLabelText('Wrestler'), { target: { value: 'ace' } });
  fireEvent.click(screen.getByRole('button', { name: 'Send offer' }));
  await waitFor(() => expect(screen.getByRole('status').textContent).toBe('AWAY: You\'re not serious.'));
  expect((screen.getByLabelText('Wrestler') as HTMLSelectElement).value).toBe('ace');
  send.mockResolvedValue({ ...loan, with_ai: true, said: 'Here\'s what it costs.' });
  fireEvent.click(screen.getByRole('button', { name: 'Send offer' }));
  await waitFor(() => expect(screen.getByRole('status').textContent)
    .toBe('AWAY made you a counter-offer: "Here\'s what it costs."'));
});
