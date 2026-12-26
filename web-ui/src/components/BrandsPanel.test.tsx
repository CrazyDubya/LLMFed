// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type BrandsView, type BrandWrestler } from '../api/client';
import BrandsPanel from './BrandsPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const unsplit: BrandsView = {
  split: false, roster_size: 12, min_per_brand: 4, max_brands: 3, can_split: true, protect_per_brand: 3,
  next_draft_week: '2026-04-08', draft_day: '2026-04-15', brands: [], unassigned: [],
  draft_week: null, last_draft: null,
};

const star = (id: string, name: string): BrandWrestler => ({
  id, name, popularity: 70, gender: 'male', is_champion: false, protected: false, how: 'split',
});

const split: BrandsView = {
  ...unsplit, split: true, can_split: false,
  brands: [
    { id: 'red', name: 'Red', show_name: 'Monday Night', show_day: 0, day_name: 'Monday', wrestlers: [star('a', 'Ace')] },
    { id: 'blue', name: 'Blue', show_name: 'Friday Night', show_day: 4, day_name: 'Friday', wrestlers: [star('b', 'Bolt')] },
  ],
};

it('splits the roster into the brands you name', async () => {
  vi.spyOn(api, 'getBrands').mockResolvedValue(unsplit);
  const doSplit = vi.spyOn(api, 'splitBrands').mockResolvedValue(split);
  renderWithQuery(<BrandsPanel worldId="w" />);
  fireEvent.change(await screen.findByLabelText('Brand 1 show'), { target: { value: 'Monday Mayhem' } });
  fireEvent.change(screen.getByLabelText('Brand 2 day'), { target: { value: '3' } });
  fireEvent.click(screen.getByRole('button', { name: 'Split the roster' }));
  await waitFor(() => expect(doSplit).toHaveBeenCalledWith('w', [
    { name: 'Red', show_name: 'Monday Mayhem', show_day: 0 },
    { name: 'Blue', show_name: 'Friday Night', show_day: 3 },
  ]));
  expect(await screen.findByText(/Monday Night, Mondays/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Protect' })).toBeNull();
});

it('protects and swaps wrestlers in draft week', async () => {
  const week = { ...split, draft_week: { year: 2026, opened: '2026-04-08', draft_day: '2026-04-15', trades: 0 } };
  vi.spyOn(api, 'getBrands').mockResolvedValue(week);
  const protect = vi.spyOn(api, 'protectBrandWrestler').mockResolvedValue(week);
  const trade = vi.spyOn(api, 'tradeBrandWrestlers').mockResolvedValue(week);
  renderWithQuery(<BrandsPanel worldId="w" />);
  expect(await screen.findByRole('status')).toBeTruthy();
  fireEvent.click(screen.getAllByRole('button', { name: 'Protect' })[0]);
  await waitFor(() => expect(protect).toHaveBeenCalledWith('w', 'a', true));
  fireEvent.click(screen.getAllByRole('button', { name: 'Trade' })[0]);
  fireEvent.click(await screen.findByRole('button', { name: 'Swap' }));
  await waitFor(() => expect(trade).toHaveBeenCalledWith('w', 'a', 'b'));
});

it('says how many wrestlers a split needs', async () => {
  vi.spyOn(api, 'getBrands').mockResolvedValue({ ...unsplit, can_split: false, roster_size: 5 });
  renderWithQuery(<BrandsPanel worldId="w" />);
  expect(await screen.findByText(/needs at least 8 signed wrestlers. You have 5/)).toBeTruthy();
});

it('sets a title and a PPV to one brand', async () => {
  const withTitles: BrandsView = {
    ...split,
    titles: [
      { id: 't1', name: 'World Title', brand_id: null, holder: null, holder_brand_id: null },
      { id: 't2', name: 'TV Title', brand_id: null, holder: 'Ace', holder_brand_id: 'red' },
    ],
    ppvs: [{ id: 'p1', name: 'Summer Clash', date: '2026-07-01', brand_id: null }],
  };
  vi.spyOn(api, 'getBrands').mockResolvedValue(withTitles);
  const setTitle = vi.spyOn(api, 'setTitleBrand').mockResolvedValue(withTitles);
  const setPpv = vi.spyOn(api, 'setPpvBrand').mockResolvedValue(withTitles);
  renderWithQuery(<BrandsPanel worldId="w" />);
  const tv = await screen.findByLabelText('Brand for TV Title') as HTMLSelectElement;
  const blue = Array.from(tv.options).find(o => o.value === 'blue')!;
  expect(blue.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Brand for World Title'), { target: { value: 'blue' } });
  await waitFor(() => expect(setTitle).toHaveBeenCalledWith('w', 't1', 'blue'));
  fireEvent.change(screen.getByLabelText('Brand for Summer Clash'), { target: { value: 'red' } });
  await waitFor(() => expect(setPpv).toHaveBeenCalledWith('w', 'p1', 'red'));
});

it('previews the draft in draft week', async () => {
  vi.spyOn(api, 'getBrands').mockResolvedValue({ ...split, draft_week: {
    year: 2026, opened: '2026-04-08', draft_day: '2026-04-15', trades: 0,
    preview: [{ round: 1, pick: 1, brand: 'Raw', wrestler: 'Ace' }, { round: 1, pick: 2, brand: 'Blue', wrestler: 'Bea' }],
  } });
  renderWithQuery(<BrandsPanel worldId="w" />);
  const preview = await screen.findByTestId('draft-preview');
  expect(preview.textContent).toContain('Round 1, pick 1: Raw takes Ace');
  expect(preview.textContent).toContain('Round 1, pick 2: Blue takes Bea');
});
