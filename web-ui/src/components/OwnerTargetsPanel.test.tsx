// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type OwnerTargets } from '../api/client';
import OwnerTargetsPanel, { targetLine } from './OwnerTargetsPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const view: OwnerTargets = {
  federation_id: 'f', has_board: true,
  current: {
    quarter: '2026-Q2', starts_on: '2026-04-01', ends_on: '2026-06-30', days_left: 71, shows: 1,
    bonus_per_target: 10000, dropped: null, can_argue: false,
    targets: [
      { key: 'rating', label: 'Show quality', goal: 3.3, last_quarter: 3.2, actual: 3.0, met: false, pays: 1, harder: false, could_be: 3.6 },
      { key: 'fill', label: 'Full houses', goal: 0.6, last_quarter: null, actual: 0.65, met: true, pays: 1, harder: false, could_be: 0.7 },
      { key: 'money', label: 'In the black', goal: 0, last_quarter: null, actual: -5000, met: false, pays: 1, harder: false, could_be: 25000 },
    ],
  },
  history: [{ quarter: '2026-Q1', verdict: 'The board is satisfied with 2026-Q1: 2 of 3 targets met.', reward: 20000, met: 2, total: 3 }],
};

it('shows each target with its progress and the past quarters', async () => {
  vi.spyOn(api, 'getOwnerTargets').mockResolvedValue(view);
  render(<OwnerTargetsPanel federationId="f" />);
  expect(await screen.findByText("The board's targets for 2026-Q2")).toBeDefined();
  expect(screen.getByTestId('target-rating').textContent).toContain('average 3.3 stars or better. So far 3.00.');
  expect(screen.getByTestId('target-rating').textContent).toContain('behind');
  expect(screen.getByTestId('target-fill').textContent).toContain('on track');
  expect(screen.getByTestId('target-money').textContent).toContain('So far -$5,000.');
  expect(screen.getByText(/2 of 3 targets met\. Bonus \$20,000\./)).toBeDefined();
});

it('shows nothing for a promotion with no board', async () => {
  const get = vi.spyOn(api, 'getOwnerTargets').mockResolvedValue({ federation_id: 'f', has_board: false, current: null, history: [] });
  const { container } = render(<OwnerTargetsPanel federationId="f" />);
  await vi.waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});

it('words a target with no shows yet', () => {
  expect(targetLine({ key: 'fill', label: 'Full houses', goal: 0.6, last_quarter: null, actual: null, met: null, pays: 1, harder: false }))
    .toBe('Full houses: fill 60% of seats on average. So far no shows.');
});

it('argues for a harder target or trades one away while the board is listening', async () => {
  const cur = view.current!;
  vi.spyOn(api, 'getOwnerTargets').mockResolvedValue({ ...view, current: { ...cur, can_argue: true } });
  const raised = { ...cur.targets[0], goal: 3.6, pays: 2, harder: true, could_be: null };
  const argue = vi.spyOn(api, 'argueOwnerTarget')
    .mockResolvedValueOnce({ ...view, current: { ...cur, can_argue: true, targets: [raised, cur.targets[1], cur.targets[2]] } })
    .mockResolvedValueOnce({ ...view, current: { ...cur, can_argue: true, dropped: 'In the black', targets: [raised, cur.targets[1]] } });
  render(<OwnerTargetsPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Show quality, 3.6 stars' }));
  expect((await screen.findByText('Pays $20,000.')).textContent).toBeTruthy();
  expect(argue).toHaveBeenCalledWith('f', 'rating', undefined);
  fireEvent.change(screen.getByLabelText('Or trade one away:'), { target: { value: 'money' } });
  fireEvent.click(screen.getByRole('button', { name: 'for Full houses at 70%' }));
  expect(await screen.findByText('The board dropped In the black this quarter.')).toBeDefined();
  expect(argue).toHaveBeenLastCalledWith('f', 'fill', 'money');
});
