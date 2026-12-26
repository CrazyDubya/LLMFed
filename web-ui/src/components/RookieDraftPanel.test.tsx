// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type RookieDraft } from '../api/client';
import RookieDraftPanel from './RookieDraftPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const rookie = (id: string, name: string) => ({ id, name, age: 20, gender: 'female', style: 'brawler', low: 40, high: 52, talks: 'fine' });
const draft: RookieDraft = { on: true, rounds: 2, salary: 500, years: 2, night: '2027-01-15', ranked: false, in_it: true,
  class: [rookie('a', 'Ana'), rookie('b', 'Bo'), rookie('c', 'Cy')], order: ['Red', 'Blue'],
  last: { year: 2026, picks: [{ pick: 1, federation: 'Blue', name: 'Di', wrestler_id: 'd' }, { pick: 2, federation: 'Red', name: null, wrestler_id: null }], undrafted: [] } };

it('moves a rookie up your list and shows the last draft', async () => {
  vi.spyOn(api, 'getRookieDraft').mockResolvedValue(draft);
  const rank = vi.spyOn(api, 'rankRookies').mockResolvedValue({ ...draft, ranked: true });
  render(<MemoryRouter><RookieDraftPanel federationId="f" /></MemoryRouter>);
  expect(await screen.findByText(/The order: Red, Blue/)).toBeDefined();
  expect(screen.getByText('2. Red: passed, no room')).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Put Cy first' }));
  await waitFor(() => expect(rank).toHaveBeenCalledWith('f', ['c', 'a', 'b']));
});
