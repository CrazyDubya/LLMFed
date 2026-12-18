// @vitest-environment jsdom
import { cleanup, screen } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type CareerSoFar as Career } from '../api/client';
import CareerSoFar from './CareerSoFar';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const memory = (id: string, tier: number, label: string, summary: string) => ({
  id, tier, label, summary, period_start: '', period_end: '', salient: {}, source: 'template' as const,
});

it('shows the record, each year and recent months', async () => {
  const career: Career = {
    wrestler_id: 'me', name: 'Me',
    record: { wins: 17, losses: 8, draws: 1, matches: 26 },
    years: [memory('y1', 2, '2027', 'In 2027 you went 12-3 in 15 matches.')],
    months: [memory('m1', 1, 'January 2028', 'In January 2028 you went 2-0 in 2 matches.')],
  };
  const get = vi.spyOn(api, 'getWrestlerCareer').mockResolvedValue(career);
  renderWithQuery(<CareerSoFar wrestlerId="me" dayKey="2028-02-10" />);
  expect(await screen.findByText('In 2027 you went 12-3 in 15 matches.')).toBeDefined();
  expect(screen.getByText('17-8-1')).toBeDefined();
  expect(screen.getByText('January 2028')).toBeDefined();
  expect(get).toHaveBeenCalledWith('me', expect.anything());
});

it('says when memories are written if there are none yet', async () => {
  vi.spyOn(api, 'getWrestlerCareer').mockResolvedValue({
    wrestler_id: 'me', name: 'Me', record: { wins: 0, losses: 0, draws: 0, matches: 0 }, years: [], months: [],
  });
  renderWithQuery(<CareerSoFar wrestlerId="me" />);
  expect(await screen.findByText(/Each month is written up on the 1st/)).toBeDefined();
  expect(screen.queryByText(/All-time record/)).toBeNull();
});

it('reloads each game day, so the all-time record stays current', async () => {
  const get = vi.spyOn(api, 'getWrestlerCareer').mockResolvedValue({
    wrestler_id: 'me', name: 'Me', record: { wins: 0, losses: 0, draws: 0, matches: 0 }, years: [], months: [],
  });
  const { rerender } = renderWithQuery(<CareerSoFar wrestlerId="me" dayKey="2028-02-10" />);
  await screen.findByText(/Each month/);
  expect(get).toHaveBeenCalledTimes(1);
  rerender(<CareerSoFar wrestlerId="me" dayKey="2028-02-10" />);
  expect(get).toHaveBeenCalledTimes(1);
  rerender(<CareerSoFar wrestlerId="me" dayKey="2028-02-11" />);
  await screen.findByText(/Each month/);
  expect(get).toHaveBeenCalledTimes(2);
});

it('says so when the history cannot load', async () => {
  vi.spyOn(api, 'getWrestlerCareer').mockRejectedValue(new Error('down'));
  renderWithQuery(<CareerSoFar wrestlerId="me" />);
  expect(await screen.findByText('Your career history is unavailable right now.')).toBeDefined();
});
