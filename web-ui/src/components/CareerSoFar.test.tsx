// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type CareerSoFar as Career } from '../api/client';
import CareerSoFar from './CareerSoFar';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const memory = (
  id: string,
  tier: number,
  label: string,
  summary: string,
  source: 'template' | 'llm' | 'player' = 'template',
) => ({
  id, tier, label, summary, period_start: '', period_end: '', salient: {}, source,
});

it('shows the record, each year and recent months', async () => {
  const career: Career = {
    wrestler_id: 'me', name: 'Me',
    record: { wins: 17, losses: 8, draws: 1, matches: 26 },
    years: [memory('y1', 2, '2027', 'In 2027 you went 12-3 in 15 matches.')],
    months: [memory('m1', 1, 'January 2028', 'In January 2028 you went 2-0 in 2 matches.')],
  };
  const get = vi.spyOn(api, 'getWrestlerCareer').mockResolvedValue(career);
  render(<CareerSoFar wrestlerId="me" dayKey="2028-02-10" />);
  expect(await screen.findByText('In 2027 you went 12-3 in 15 matches.')).toBeDefined();
  expect(screen.getByText('17-8-1')).toBeDefined();
  expect(screen.getByText('January 2028')).toBeDefined();
  expect(get).toHaveBeenCalledWith('me', expect.anything());
});

it('says when memories are written if there are none yet', async () => {
  vi.spyOn(api, 'getWrestlerCareer').mockResolvedValue({
    wrestler_id: 'me', name: 'Me', record: { wins: 0, losses: 0, draws: 0, matches: 0 }, years: [], months: [],
  });
  render(<CareerSoFar wrestlerId="me" />);
  expect(await screen.findByText(/Each month is written up on the 1st/)).toBeDefined();
  expect(screen.queryByText(/All-time record/)).toBeNull();
});

it('reloads each game day, so the all-time record stays current', async () => {
  const get = vi.spyOn(api, 'getWrestlerCareer').mockResolvedValue({
    wrestler_id: 'me', name: 'Me', record: { wins: 0, losses: 0, draws: 0, matches: 0 }, years: [], months: [],
  });
  const { rerender } = render(<CareerSoFar wrestlerId="me" dayKey="2028-02-10" />);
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
  render(<CareerSoFar wrestlerId="me" />);
  expect(await screen.findByText('Your career history is unavailable right now.')).toBeDefined();
});

it('shows provenance badges and lets the player edit a memory inline', async () => {
  const career: Career = {
    wrestler_id: 'me', name: 'Me',
    record: { wins: 5, losses: 1, draws: 0, matches: 6 },
    years: [memory('y1', 2, '2025', 'Captured the heavyweight title.', 'llm')],
    months: [memory('m1', 1, 'April 2026', 'Went 3-0 in April.', 'template')],
  };
  vi.spyOn(api, 'getWrestlerCareer').mockResolvedValue(career);
  const patch = vi.spyOn(api, 'updateWrestlerMemory').mockResolvedValue(
    memory('m1', 1, 'April 2026', 'Defended the belt in a steel cage rematch.', 'player'),
  );

  render(<CareerSoFar wrestlerId="me" />);
  expect(await screen.findByText('Written by AI')).toBeDefined();
  expect(screen.getByText('Template')).toBeDefined();

  fireEvent.click(screen.getByRole('button', { name: 'Edit April 2026 memory' }));
  const textarea = screen.getByLabelText('Summary for April 2026');
  fireEvent.change(textarea, { target: { value: 'Defended the belt in a steel cage rematch.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));

  expect(await screen.findByText('Defended the belt in a steel cage rematch.')).toBeDefined();
  expect(await screen.findByText('Player edited')).toBeDefined();
  expect(patch).toHaveBeenCalledWith('me', 'm1', 'Defended the belt in a steel cage rematch.');
});
