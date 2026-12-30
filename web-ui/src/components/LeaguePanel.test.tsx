// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import type { LeagueView } from '../api/client';
import LeaguePanel from './LeaguePanel';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function view(overrides: Partial<LeagueView> = {}): LeagueView {
  return {
    shared: true,
    rules: { on: true, salary_cap: 60000, roster_min: 4, roster_max: 20, deadline: '11-01', host_veto: true },
    is_host: true,
    deadline_passed: false,
    teams: [
      { federation_id: 'f1', name: 'Summit', roster: 7, yours: true, payroll: 35000, cap_room: 25000 },
      { federation_id: 'f2', name: 'Harbor', roster: 6, yours: false, payroll: null, cap_room: null },
    ],
    log: [{ date: '2026-01-04', kind: 'signing', text: 'Ace signed with Summit', federation_ids: ['f1'] }],
    awaiting_host: [{
      id: 'deal-1', kind: 'trade', agreed_on: '2026-01-03', proposer: 'Harbor', partner: 'Gulf',
      trade: { give: ['Nova'], get: ['Brute'], cash: 0 },
    }],
    ...overrides,
  };
}

function stubFetch(responses: unknown[]) {
  const calls: { url: string; init?: RequestInit }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init });
    const body = responses.shift() ?? responses[responses.length - 1];
    return new Response(JSON.stringify(body), { status: 200, headers: { 'Content-Type': 'application/json' } });
  }));
  return calls;
}

it('shows the rules, your payroll, and deals waiting on the host', async () => {
  const calls = stubFetch([view(), { id: 'deal-1', status: 'vetoed', outcome: 'The host vetoed it.' },
    view({ awaiting_host: [] })]);
  renderWithQuery(<LeaguePanel worldId="world-1" />);
  expect(await screen.findByText('Salary cap $60,000 a week.')).toBeTruthy();
  expect(screen.getByText(/35,000 a week, \$25,000 under the cap/)).toBeTruthy();
  expect(screen.getByText('6 wrestlers')).toBeTruthy();
  expect(screen.getByText(/Nova to Gulf; Brute to Harbor/)).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Veto' }));
  await waitFor(() => expect(screen.queryByText(/Nova to Gulf/)).toBeNull());
  const decision = calls.find(c => c.url.includes('/deals/deal-1/host'));
  expect(JSON.parse(String(decision?.init?.body))).toEqual({ approve: false });
});

it('lets the host change the rules', async () => {
  const calls = stubFetch([view(), view({ rules: { ...view().rules, salary_cap: null } })]);
  renderWithQuery(<LeaguePanel worldId="world-1" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Change' }));
  fireEvent.change(screen.getByLabelText('Salary cap'), { target: { value: '' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save rules' }));
  expect(await screen.findByText('No salary cap.')).toBeTruthy();
  const put = calls.find(c => c.init?.method === 'PUT');
  expect(JSON.parse(String(put?.init?.body))).toMatchObject({ salary_cap: null, roster_max: 20, deadline: '11-01' });
});

it('shows nothing in a solo world', async () => {
  stubFetch([view({ shared: false })]);
  const { container } = renderWithQuery(<LeaguePanel worldId="world-1" />);
  await waitFor(() => expect(container.innerHTML).toBe(''));
});
