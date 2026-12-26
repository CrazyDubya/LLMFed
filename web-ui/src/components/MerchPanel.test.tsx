// @vitest-environment jsdom
import { cleanup, screen } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type MerchReport } from '../api/client';
import MerchPanel from './MerchPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const report: MerchReport = {
  federation_id: 'f1', month: '2026-03', months: ['2026-03', '2026-02', '2026-01'],
  this_month: { revenue: 2000, paid_to_talent: 200 },
  top_sellers: [
    { rank: 1, wrestler_id: 'star', wrestler: 'Star', revenue: 1500, cut: 150, shows: 3, share: 0.6 },
    { rank: 6, wrestler_id: 'mid', wrestler: 'Mid', revenue: 1000, cut: 100, shows: 1, share: 0.4 },
  ],
  renewal_bonus: { '1': 0.1, '2': 0.07, '3': 0.05, '4': 0.03, '5': 0.03 },
};

it('lists the top sellers, their cut and who asks for more', async () => {
  vi.spyOn(api, 'getMerch').mockResolvedValue(report);
  renderWithQuery(<MemoryRouter><MerchPanel federationId="f1" /></MemoryRouter>);
  expect(await screen.findByText('This month: $2,000 sold, $200 paid to talent.')).toBeTruthy();
  expect(screen.getByRole('link', { name: 'Star' })).toBeTruthy();
  expect(screen.getByText('asks +10% at renewal')).toBeTruthy();
  expect(screen.getAllByText(/asks \+/)).toHaveLength(1);
  expect(screen.getByText('60%')).toBeTruthy();
});

it('says when nothing has sold yet', async () => {
  vi.spyOn(api, 'getMerch').mockResolvedValue({ ...report, top_sellers: [] });
  renderWithQuery(<MemoryRouter><MerchPanel federationId="f1" /></MemoryRouter>);
  expect(await screen.findByText('No merch sold in the last three months yet.')).toBeTruthy();
});

it('shows a load error', async () => {
  vi.spyOn(api, 'getMerch').mockRejectedValue(new Error('Federation not found'));
  renderWithQuery(<MemoryRouter><MerchPanel federationId="f1" /></MemoryRouter>);
  expect((await screen.findByRole('alert')).textContent).toBe('Federation not found');
});
