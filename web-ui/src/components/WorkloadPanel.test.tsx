// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Workload, type WorkloadRow } from '../api/client';
import WorkloadPanel from './WorkloadPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const row = (over: Partial<WorkloadRow>): WorkloadRow => ({
  wrestler_id: 'x', name: 'X', matches: 1, minutes: 10, matches_this_week: 0, condition: 90, injury_risk: 1,
  injured: false, warnings: [], ...over,
});

const view: Workload = {
  federation_id: 'f', as_of: '2026-03-03', window_days: 30, overwork_per_week: 3,
  wrestlers: [
    row({ wrestler_id: 'c', name: 'Crusher', condition: 20, injury_risk: 2, warnings: ['worn'], matches: 6, minutes: 80 }),
    row({ wrestler_id: 'b', name: 'Blaze', matches_this_week: 3, warnings: ['overworked'] }),
    ...Array.from({ length: 8 }, (_, i) => row({ wrestler_id: `r${i}`, name: `Rest ${i}` })),
  ],
};

it('puts wrestlers at risk first with what to watch', async () => {
  vi.spyOn(api, 'getWorkload').mockResolvedValue(view);
  render(<WorkloadPanel federationId="f" />);
  const rows = await screen.findAllByTestId('workload-row');
  expect(rows).toHaveLength(8);
  expect(rows[0].textContent).toContain('worn down, injury risk ×2.0 when booked');
  expect(rows[0].textContent).toContain('680');
  expect(rows[1].textContent).toContain('3 matches this week (conditioning drops at 3)');
  expect(screen.getByTestId('workload-summary').textContent).toBe('2 wrestlers need a lighter load.');
  fireEvent.click(screen.getByRole('button', { name: 'Show all 10' }));
  expect(screen.getAllByTestId('workload-row')).toHaveLength(10);
});

it('says so when nobody is at risk', async () => {
  vi.spyOn(api, 'getWorkload').mockResolvedValue({ ...view, wrestlers: [row({})] });
  render(<WorkloadPanel federationId="f" />);
  expect((await screen.findByTestId('workload-summary')).textContent).toContain('Nobody is overworked');
});
