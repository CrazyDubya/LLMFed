// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import BookShowForm from './BookShowForm';

const markets = [{
  region: 'Midwest', regional_strength: 75, is_home_region: false,
  tiers: [
    { tier: 'club', min_capacity: 1, suggested_capacity: 1200, venue_cost: 1500, venues: ['Davis Arena'] },
    { tier: 'arena', min_capacity: 1501, suggested_capacity: 7500, venue_cost: 10000, venues: [] },
  ],
}, {
  region: 'Northeast', regional_strength: 80, is_home_region: true,
  tiers: [
    { tier: 'club', min_capacity: 1, suggested_capacity: 1200, venue_cost: 1500, venues: ['Webster Hall'] },
  ],
}];

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderForm(loadMarkets = () => Response.json(markets), created: object = { id: 'show', name: 'Friday Live' }) {
  const submit = vi.fn();
  const fetch = vi.fn(async (path: string, options?: RequestInit) => {
    if (path.endsWith('/venues')) return loadMarkets();
    if (options?.method === 'POST') {
      submit(JSON.parse(String(options.body)));
      return Response.json(created, { status: 201 });
    }
    return Response.json([{ id: 'preset', name: 'Tour', show_type: 'weekly', capacity: 1200,
      venue: 'Davis Arena', region: 'Midwest', slots: [] }]);
  });
  vi.stubGlobal('fetch', fetch);
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(<QueryClientProvider client={queryClient}><MemoryRouter>
    <BookShowForm federationId="fed" currentDate="2026-01-15" defaultName="Friday Live" defaultVenue="Local Hall"
      refreshShows={async () => {}} visible />
  </MemoryRouter></QueryClientProvider>);
  return { fetch, submit };
}

it('uses a selected market and suggested room, and updates the estimate when capacity is edited', async () => {
  const { submit } = renderForm();
  const market = await screen.findByLabelText('Market');
  expect(within(market).getByRole('option', { name: /Midwest.*75/ })).toBeTruthy();
  fireEvent.change(market, { target: { value: 'Midwest' } });
  fireEvent.change(screen.getByLabelText('Suggested venue'), { target: { value: 'Davis Arena' } });
  expect(screen.getByLabelText<HTMLInputElement>('Venue', { exact: true }).value).toBe('Davis Arena');
  expect(screen.getByDisplayValue('1200')).toBeTruthy();
  expect(await screen.findByText(/Demand: 75\/100/)).toBeTruthy();
  expect(screen.getByText(/Estimated room cost: \$1,500/)).toBeTruthy();

  fireEvent.change(screen.getByLabelText('Venue', { exact: true }), { target: { value: 'Custom Hall' } });
  fireEvent.change(screen.getByLabelText('Capacity'), { target: { value: '1501' } });
  expect(screen.getByText(/Estimated room cost: \$10,000/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Book New Show' }));
  expect(submit).toHaveBeenCalledWith(expect.objectContaining({
    region: 'Midwest', venue: 'Custom Hall', capacity: 1501,
  }));
  await screen.findByRole('status');
});

it.each([
  ['Davis Arena', 'Local Hall'],
  ['Custom Hall', 'Custom Hall'],
])('switches markets without carrying over a catalog venue (%s)', async (enteredVenue, expectedVenue) => {
  const { submit } = renderForm();
  const market = await screen.findByLabelText('Market');
  fireEvent.change(market, { target: { value: 'Midwest' } });
  fireEvent.change(screen.getByLabelText('Suggested venue'), { target: { value: 'Davis Arena' } });
  const venue = screen.getByLabelText<HTMLInputElement>('Venue', { exact: true });
  fireEvent.change(venue, { target: { value: enteredVenue } });
  fireEvent.change(screen.getByLabelText('Capacity'), { target: { value: '1300' } });
  fireEvent.change(market, { target: { value: 'Northeast' } });
  expect(venue.value).toBe(expectedVenue);

  fireEvent.click(screen.getByRole('button', { name: 'Book New Show' }));
  expect(submit).toHaveBeenCalledWith(expect.objectContaining({
    region: 'Northeast', venue: expectedVenue, capacity: 1300,
  }));
  await screen.findByRole('status');
});

it('restores the market from a preset, but hides it and leaves it unset for PPVs', async () => {
  const { submit } = renderForm();
  await screen.findByRole('option', { name: 'Tour' });
  fireEvent.change(screen.getByLabelText('Show preset'), { target: { value: 'preset' } });
  expect(await screen.findByText(/Demand: 75\/100/)).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Show type'), { target: { value: 'ppv' } });
  expect(screen.queryByLabelText('Market')).toBeNull();
  expect(screen.queryByText(/Estimated room cost/)).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Book New Show' }));
  expect(submit.mock.lastCall?.[0]).not.toHaveProperty('region');
  await screen.findByRole('status');
});

it.each([
  [() => Response.json([], { status: 503 }), 'Markets could not be loaded.'],
  [() => Response.json([]), 'No markets available.'],
])('allows free-text bookings without a market catalog', async (load, message) => {
  const { submit } = renderForm(load);
  await screen.findByText(message);
  fireEvent.click(screen.getByRole('button', { name: 'Book New Show' }));
  expect(submit.mock.lastCall?.[0]).not.toHaveProperty('region');
  expect(submit.mock.lastCall?.[0].venue).toBe('Local Hall');
  await screen.findByRole('status');
});

it('warns when a new show lands on a rival PPV night', async () => {
  renderForm(() => Response.json(markets), { id: 'show', name: 'Friday Live',
    clash_warning: "Same night as Rival's Mayhem: fans split, so expect about 75% of the usual PPV buys." });
  await screen.findByLabelText('Market');
  fireEvent.click(screen.getByRole('button', { name: 'Book New Show' }));
  expect((await screen.findByTestId('ppv-clash')).textContent).toContain('75%');
});

it('says what a market remembers of the last show there', async () => {
  renderForm(() => Response.json([{ ...markets[0], crowd_memory: {
    show: 'Fall Brawl', rating: 4.5, date: '2026-01-01', days_ago: 14, fill_change: 0.0507 } }]));
  const market = await screen.findByLabelText('Market');
  fireEvent.change(market, { target: { value: 'Midwest' } });
  const note = await screen.findByTestId('crowd-memory');
  expect(note.textContent).toContain('Fall Brawl (4.5 stars, 14 days ago)');
  expect(note.textContent).toContain('easier to fill, about 5% of the room');
});

it('warns when a market already has too many shows this month', async () => {
  renderForm(() => Response.json([{ ...markets[0], saturation: {
    region: 'Midwest', shows: 7, free: 4, fill_change: -0.09 } }]));
  const market = await screen.findByLabelText('Market');
  fireEvent.change(market, { target: { value: 'Midwest' } });
  expect((await screen.findByTestId('market-saturation')).textContent)
    .toBe('7 shows in Midwest in the last 30 days: the crowd is stretched, about 9% of the room harder to fill.');
});
