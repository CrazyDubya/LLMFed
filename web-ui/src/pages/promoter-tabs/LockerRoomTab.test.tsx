// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { FederationIntents, WrestlerIntent } from '../../api/client';
import LockerRoomTab from './LockerRoomTab';

afterEach(cleanup);

function intent(overrides: Partial<WrestlerIntent>): WrestlerIntent {
  return {
    id: 'i1', world_id: 'w', federation_id: 'f', wrestler_id: 'atlas', wrestler_name: 'Atlas Stone',
    intent_type: 'match_request', target_wrestler_id: null, target_wrestler_name: null, championship_id: null,
    payload: {}, source: 'agent', status: 'pending', created_date: '2026-03-02', resolved_date: null,
    resolution_note: null, ...overrides,
  };
}

const data: FederationIntents = {
  federation_id: 'f',
  pending_count: 2,
  intents: [
    intent({ id: 'title', intent_type: 'title_shot', payload: { deferred: 1 } }),
    intent({
      id: 'feud', wrestler_name: 'Blake Mercer', intent_type: 'feud_proposal',
      target_wrestler_id: 'atlas', target_wrestler_name: 'Atlas Stone',
    }),
    intent({ id: 'old', status: 'denied', resolved_date: '2026-03-01', resolution_note: 'Booker score 30 (needs 50)' }),
    intent({ id: 'older', status: 'granted', resolved_date: '2026-03-03' }),
  ],
};

it('lists pending requests in plain words and sends the decision with the note', async () => {
  const onResolve = vi.fn(async () => {});
  render(<LockerRoomTab data={data} error="" busyId={null} onResolve={onResolve} onRetry={() => {}} />);

  expect(screen.getByRole('heading', { name: 'Waiting on you (2)' })).toBeDefined();
  const title = screen.getByRole('listitem', { name: 'Atlas Stone wants a title shot' });
  expect(within(title).getByText(/put off 1 time$/)).toBeDefined();
  const feud = screen.getByRole('listitem', { name: 'Blake Mercer wants a feud with Atlas Stone' });

  fireEvent.change(within(feud).getByLabelText('Note for Blake Mercer'), { target: { value: '  Not this month  ' } });
  fireEvent.click(within(feud).getByRole('button', { name: 'Deny' }));
  await waitFor(() => expect(onResolve).toHaveBeenCalledWith('feud', 'deny', 'Not this month'));

  fireEvent.click(within(title).getByRole('button', { name: 'Grant' }));
  await waitFor(() => expect(onResolve).toHaveBeenCalledWith('title', 'grant', undefined));
});

it('shows answered requests newest first with their outcome', () => {
  render(<LockerRoomTab data={data} error="" busyId={null} onResolve={async () => {}} onRetry={() => {}} />);
  const answered = screen.getByRole('heading', { name: 'Recently answered' }).parentElement!;
  const rows = within(answered).getAllByRole('listitem');
  expect(rows.map(row => within(row).getByText(/^(Granted|Turned down)$/).textContent)).toEqual(['Granted', 'Turned down']);
  expect(within(answered).getByText('Booker score 30 (needs 50)')).toBeDefined();
});

it('disables the buttons of a request being answered and offers a retry on error', () => {
  const onRetry = vi.fn();
  render(<LockerRoomTab data={data} error="Server down" busyId="title" onResolve={async () => {}} onRetry={onRetry} />);
  const title = screen.getByRole('listitem', { name: 'Atlas Stone wants a title shot' });
  expect((within(title).getByRole('button', { name: 'Grant' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(within(screen.getByRole('alert')).getByRole('button', { name: 'Retry' }));
  expect(onRetry).toHaveBeenCalled();
});

it('says when nobody is waiting', () => {
  render(<LockerRoomTab data={{ federation_id: 'f', pending_count: 0, intents: [] }} error="" busyId={null}
    onResolve={async () => {}} onRetry={() => {}} />);
  expect(screen.getByText('Nobody is waiting on an answer.')).toBeDefined();
});

it('shows career asks in plain words with what ignoring them costs', () => {
  const asks: FederationIntents = {
    federation_id: 'f',
    pending_count: 3,
    intents: [
      intent({ id: 'raise', intent_type: 'raise_request',
               payload: { cost: 'Their morale drops and their next contract ask goes up 10%.' } }),
      intent({ id: 'rest', wrestler_name: 'Blake Mercer', intent_type: 'time_off' }),
      intent({ id: 'cold', wrestler_name: 'Cass Vale', intent_type: 'booking_complaint',
               payload: { days_unused: 30 } }),
    ],
  };
  render(<LockerRoomTab data={asks} error="" busyId={null} onResolve={async () => {}} onRetry={() => {}} />);
  const raise = screen.getByRole('listitem', { name: 'Atlas Stone wants a raise' });
  expect(within(raise).getByTestId('intent-cost').textContent)
    .toBe('If you say no or let it sit: Their morale drops and their next contract ask goes up 10%.');
  const rest = screen.getByRole('listitem', { name: 'Blake Mercer wants some time off to rest' });
  expect(within(rest).queryByTestId('intent-cost')).toBeNull();
  expect(screen.getByRole('listitem', { name: "Cass Vale says they haven't been booked in 30 days" })).toBeDefined();
});
