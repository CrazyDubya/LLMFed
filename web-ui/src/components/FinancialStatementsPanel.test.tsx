// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type QuarterStatement } from '../api/client';
import FinancialStatementsPanel from './FinancialStatementsPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const quarter = (label: string, net: number, other = 0): QuarterStatement => ({
  quarter: label, weeks: 13, from: '2026-01-04', to: '2026-03-29',
  income: [{ key: 'tv', label: 'TV money', amount: 260000 }, { key: 'gates', label: 'Ticket gates', amount: 500000 }],
  costs: [{ key: 'salaries', label: 'Salaries', amount: -700000 }],
  other: { key: 'other_show_money', label: 'Other show money', amount: other },
  total_income: 760000, total_costs: -700000, net, budget_at_end: 1000000,
});

it('shows the latest quarter and switches quarters', async () => {
  vi.spyOn(api, 'getStatements').mockResolvedValue({
    federation_id: 'f', quarters: [quarter('2026 Q1', 60000), quarter('2026 Q2', -12500, -2500)],
  });
  render(<FinancialStatementsPanel federationId="f" />);
  expect((await screen.findByTestId('statement-net')).textContent).toBe('-$12,500');
  expect(screen.getByText('Other show money')).toBeTruthy();
  fireEvent.change(screen.getByLabelText('Quarter'), { target: { value: '2026 Q1' } });
  expect(screen.getByTestId('statement-net').textContent).toBe('$60,000');
  expect(screen.queryByText('Other show money')).toBeNull();
  expect(screen.getByText('-$700,000')).toBeTruthy();
});

it('shows nothing before the first week is settled', async () => {
  const get = vi.spyOn(api, 'getStatements').mockResolvedValue({ federation_id: 'f', quarters: [] });
  const { container } = render(<FinancialStatementsPanel federationId="f" />);
  await vi.waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});
