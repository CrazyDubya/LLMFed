// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import type { BackstageIncident, FederationIncidents } from '../api/client';
import IncidentsPanel from './IncidentsPanel';

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

const fight: BackstageIncident = {
  id: 'inc-1', kind: 'fight', label: 'Fight', wrestler: { id: 'a', name: 'Ace' }, other: { id: 'b', name: 'Brick' },
  occurred_on: '2026-04-01', summary: 'Ace and Brick fought in catering.', status: 'open', response: null,
  handled_on: null, outcome: null, fine_amount: null, suspended_until: null, storyline_id: null,
  responses: ['fine', 'suspend', 'talk', 'storyline'], fine_preview: 3200, ignored_on: '2026-04-08',
};

function view(overrides: Partial<FederationIncidents> = {}): FederationIncidents {
  return {
    federation_id: 'f1', game_date: '2026-04-02', enabled: true, open: [fight],
    recent: [{ ...fight, id: 'inc-0', status: 'ignored', handled_on: '2026-03-30', responses: undefined }],
    suspend_weeks: [1, 4], ...overrides,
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

it('shows what happened and the ways to handle it', async () => {
  stubFetch([view()]);
  renderWithQuery(<IncidentsPanel federationId="f1" />);
  expect(await screen.findByText('Fight: Ace and Brick')).toBeTruthy();
  expect(screen.getByText('Ace and Brick fought in catering.')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Fine $3,200' })).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Make it a storyline' })).toBeTruthy();
  expect(screen.getByText(/the room will notice/)).toBeTruthy();
  expect(screen.getByText(/Left alone/)).toBeTruthy();
});

it('suspends for the weeks picked', async () => {
  const calls = stubFetch([view(), { ...fight, status: 'handled' }, view({ open: [] })]);
  renderWithQuery(<IncidentsPanel federationId="f1" />);
  await screen.findByText('Fight: Ace and Brick');
  fireEvent.change(screen.getByLabelText('Weeks suspended'), { target: { value: '3' } });
  fireEvent.click(screen.getByRole('button', { name: 'Suspend' }));
  await waitFor(() => expect(screen.getByText('Nothing needs you backstage.')).toBeTruthy());
  const post = calls.find(c => c.init?.method === 'POST');
  expect(post?.url).toContain('/incidents/inc-1/respond');
  expect(JSON.parse(String(post?.init?.body))).toEqual({ response: 'suspend', weeks: 3 });
});

it('stays out of the way in a world with incidents off', async () => {
  stubFetch([view({ enabled: false, open: [], recent: [] })]);
  const { container } = renderWithQuery(<IncidentsPanel federationId="f1" />);
  await waitFor(() => expect(container.innerHTML).toBe(''));
});
