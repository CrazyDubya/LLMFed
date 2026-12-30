// @vitest-environment jsdom
import { cleanup, fireEvent, screen, within, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type BusinessOffice } from '../api/client';
import BusinessOfficePanel from './BusinessOfficePanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const office = (over: Partial<BusinessOffice> = {}): BusinessOffice => ({
  federation_id: 'f', budget: 120000, ticket_level: 'standard', production_level: 'standard',
  ticket_levels: { cheap: { price: 0.75, fill: 0.1 }, standard: { price: 1, fill: 0 }, premium: { price: 1.3, fill: -0.1 } },
  production_levels: { lean: { weekly: -4000, rating: -0.2 }, standard: { weekly: 0, rating: 0 }, lavish: { weekly: 9000, rating: 0.2 } },
  tv_contract: null, tv_talks: null, market_value: 24000, recent_tv_rating: 1.8, recent_show_rating: 2.9,
  sponsors: [], max_sponsors: 2, last_week: null,
  ...over,
});

it('sets ticket prices and opens TV talks', async () => {
  vi.spyOn(api, 'getBusinessOffice').mockResolvedValue(office());
  const levers = vi.spyOn(api, 'setBusinessLevers').mockResolvedValue(office({ ticket_level: 'cheap' }));
  const tv = vi.spyOn(api, 'tvMove').mockResolvedValue(office({
    tv_talks: { status: 'open', network: 'Blacktop TV', offer: 21000, round: 0, counters_left: 2,
      exec_line: '"Fair number."', history: [] },
  }));
  renderWithQuery(<BusinessOfficePanel federationId="f" />);

  expect(await screen.findByText(/You aren't on TV/)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Cheap' }));
  await waitFor(() => expect(levers).toHaveBeenCalledWith('f', { ticket_level: 'cheap' }));
  expect(await screen.findByText('Fills more seats, less per head.')).toBeDefined();

  fireEvent.click(screen.getByRole('button', { name: 'Open talks with a network' }));
  expect(await screen.findByTestId('tv-talks')).toBeDefined();
  expect(tv).toHaveBeenCalledWith('f', 'open');
  const counter = screen.getByRole('button', { name: 'Counter' }) as HTMLButtonElement;
  expect(counter.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Weekly fee to ask for'), { target: { value: '25000' } });
  fireEvent.click(counter);
  await waitFor(() => expect(tv).toHaveBeenCalledWith('f', 'counter', 25000));
});

it('shows the deal, sponsors and last week\'s books', async () => {
  vi.spyOn(api, 'getBusinessOffice').mockResolvedValue(office({
    tv_contract: { network: 'WaveSport', weekly_fee: 22000, min_rating: 1.4, strikes: 1, strikes_to_cut: 3, days_left: 300 },
    sponsors: [
      { id: 's1', name: 'Hometown Hardware', kind: 'local', condition: 'None.', weekly: 3000, status: 'offered' },
      { id: 's2', name: 'Sunny Valley Cereal', kind: 'family', condition: 'No hardcore.', weekly: 6000, status: 'left',
        note: 'Pulled out after a hardcore match at Carnage.' },
    ],
    last_week: { date: '2026-01-04', income: { tv: 22000, shows: 50000, sponsors: 0 },
      costs: { salaries: 40000, operations: 9000, production: 0 }, net: 23000, notes: ['A note.'] },
  }));
  const sponsor = vi.spyOn(api, 'sponsorMove').mockResolvedValue(office());
  renderWithQuery(<BusinessOfficePanel federationId="f" />);

  expect((await screen.findByTestId('tv-contract')).textContent).toContain('WaveSport pays $22,000 a week');
  expect(screen.getByText('Sunny Valley Cereal: Pulled out after a hardcore match at Carnage.')).toBeDefined();
  const books = screen.getByRole('table', { name: "Last week's books" });
  const colHeaders = within(books).getAllByRole('columnheader');
  expect(colHeaders.map(h => h.textContent)).toEqual(['Line item', 'Amount']);
  expect(colHeaders.every(h => h.getAttribute('scope') === 'col')).toBe(true);
  const rowHeaders = within(books).getAllByRole('rowheader');
  expect(rowHeaders.map(h => h.textContent)).toEqual([
    'TV deal', 'Shows (gate, PPV, merch)', 'Sponsors', 'Salaries', 'Running costs', 'Net for the week to 2026-01-04',
  ]);
  expect(rowHeaders.every(h => h.getAttribute('scope') === 'row')).toBe(true);
  expect(within(books).getByRole('cell', { name: '$23,000' })).toBeDefined();
  expect(within(books).queryByRole('rowheader', { name: 'Production' })).toBeNull();  // a zero line is left off
  fireEvent.click(screen.getByRole('button', { name: 'Sign' }));
  await waitFor(() => expect(sponsor).toHaveBeenCalledWith('f', 's1', 'accept'));
});

it('hires medical staff', async () => {
  const medical_levels = { none: { weekly: 0, days: 0 }, basic: { weekly: 2500, days: 1 },
    good: { weekly: 6000, days: 2 }, elite: { weekly: 12000, days: 3 } };
  vi.spyOn(api, 'getBusinessOffice').mockResolvedValue(office({ medical_level: 'none', medical_levels }));
  const levers = vi.spyOn(api, 'setBusinessLevers').mockResolvedValue(office({ medical_level: 'good', medical_levels }));
  renderWithQuery(<BusinessOfficePanel federationId="f" />);
  expect((await screen.findByTestId('medical-note')).textContent).toContain('own pace');
  fireEvent.click(screen.getByRole('button', { name: /^Good/ }));
  await waitFor(() => expect(levers).toHaveBeenCalledWith('f', { medical_level: 'good' }));
  await waitFor(() => expect(screen.getByTestId('medical-note').textContent).toContain('2 day(s) sooner'));
});

it('says where the business cycle stands', async () => {
  vi.spyOn(api, 'getBusinessOffice').mockResolvedValue(office({
    business_cycle: { enabled: true, multiplier: 1.09, phase: 'boom', trend: 'falling', percent: 9 } }));
  renderWithQuery(<BusinessOfficePanel federationId="f" />);
  expect((await screen.findByTestId('business-cycle')).textContent)
    .toBe('The business is booming (+9% on crowds and TV money, falling).');
});

it('plays networks off and accepts the one picked', async () => {
  const bids = { status: 'open' as const, network: 'WaveSport', offer: 21000, round: 0, counters_left: 2, history: [],
    can_play_off: true, patience: 2, bidders: [
      { network: 'WaveSport', offer: 21000, out: false, wants: 'Wants steady ratings', min_rating: 1.4, counters_left: 2 },
      { network: 'Blacktop TV', offer: 20000, out: false, wants: 'Patient about ratings', min_rating: 1.2, counters_left: 2 },
    ] };
  vi.spyOn(api, 'getBusinessOffice').mockResolvedValue(office({ tv_talks: bids }));
  const tv = vi.spyOn(api, 'tvMove').mockResolvedValue(office({ tv_talks: bids }));
  renderWithQuery(<BusinessOfficePanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Play them off' }));
  await waitFor(() => expect(tv).toHaveBeenCalledWith('f', 'play'));
  fireEvent.click(screen.getByRole('radio', { name: /Blacktop TV/ }));
  fireEvent.click(screen.getByRole('button', { name: 'Accept $20,000' }));
  await waitFor(() => expect(tv).toHaveBeenCalledWith('f', 'accept', undefined, 'Blacktop TV'));
});
