// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Crowdfund } from '../api/client';
import CrowdfundPanel from './CrowdfundPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const empty: Crowdfund = {
  now: null, most: 3, days: 28, deliver_days: 56, next: null,
  roster: [{ id: 'a', name: 'Ada', popularity: 80 }, { id: 'b', name: 'Bo', popularity: 70 }, { id: 'c', name: 'Cy', popularity: 60 }],
};
const open: Crowdfund = {
  ...empty, roster: undefined,
  now: { status: 'open', target: 20000, raised: 5000, backers: 227, until: '2026-03-30', by: null, how: null, matches: ['Ada against Bo'], waiting: true },
};

it('picks a card, sees the targets and starts', async () => {
  vi.spyOn(api, 'getCrowdfund').mockResolvedValue(empty);
  const quote = vi.spyOn(api, 'quoteCrowdfund').mockResolvedValue({ modest: 12000, fair: 18000, bold: 26000 });
  const start = vi.spyOn(api, 'startCrowdfund').mockRejectedValueOnce(new Error('Someone on that card is hurt.')).mockResolvedValue(open);
  render(<CrowdfundPanel federationId="war" />);
  const first = await screen.findByLabelText('Match 1, first wrestler');
  const see = screen.getByRole('button', { name: 'See targets' }) as HTMLButtonElement;
  expect(see.disabled).toBe(true);
  fireEvent.change(first, { target: { value: 'a' } });
  const second = screen.getByLabelText('Match 1, second wrestler') as HTMLSelectElement;
  expect([...second.options].map(o => o.value)).toEqual(['', 'b', 'c']);
  fireEvent.change(second, { target: { value: 'b' } });
  fireEvent.click(see);
  fireEvent.click(await screen.findByRole('button', { name: 'Fair: $18,000' }));
  expect((await screen.findByRole('alert')).textContent).toBe('Someone on that card is hurt.');
  fireEvent.click(screen.getByRole('button', { name: 'Modest: $12,000' }));
  expect(await screen.findByText(/\$5,000 of \$20,000 from 227 fans/)).toBeTruthy();
  expect(screen.getByText(/nobody is pledging/)).toBeTruthy();
  expect(quote).toHaveBeenCalledWith('war', [['a', 'b']]);
  expect(start).toHaveBeenLastCalledWith('war', [['a', 'b']], 'modest');
});

it('changing the card drops the old targets', async () => {
  vi.spyOn(api, 'getCrowdfund').mockResolvedValue(empty);
  vi.spyOn(api, 'quoteCrowdfund').mockResolvedValue({ modest: 1000, fair: 2000, bold: 3000 });
  render(<CrowdfundPanel federationId="war" />);
  fireEvent.change(await screen.findByLabelText('Match 1, first wrestler'), { target: { value: 'a' } });
  fireEvent.change(screen.getByLabelText('Match 1, second wrestler'), { target: { value: 'b' } });
  fireEvent.click(screen.getByRole('button', { name: 'See targets' }));
  await screen.findByRole('button', { name: 'Bold: $3,000' });
  fireEvent.change(screen.getByLabelText('Match 1, second wrestler'), { target: { value: 'c' } });
  expect(screen.queryByRole('button', { name: 'Bold: $3,000' })).toBeNull();
});

it('says what is owed', async () => {
  vi.spyOn(api, 'getCrowdfund').mockResolvedValue({ ...open, now: { ...open.now!, status: 'owed', by: '2026-05-25', waiting: false } });
  render(<CrowdfundPanel federationId="war" />);
  expect(await screen.findByText(/Run every match on one show by 2026-05-25/)).toBeTruthy();
  expect(screen.queryByLabelText('Match 1, first wrestler')).toBeNull();
});
