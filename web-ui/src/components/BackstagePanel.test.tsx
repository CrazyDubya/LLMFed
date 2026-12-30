// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type BackstageTalk, type FederationTalks } from '../api/client';
import BackstagePanel from './BackstagePanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const promise: BackstageTalk = {
  id: 't1', wrestler_id: 'atlas', wrestler_name: 'Atlas Stone', talk_date: '2026-03-01', approach: 'promise_title_shot',
  words: null, reply: 'The Iron Title. I will be ready.', voiced_by_ai: false, outcome: 'promised',
  outcome_label: 'Holding you to a promise', grievance: null, morale_change: 8, promise_kind: 'title_shot',
  championship_id: 'belt', championship_name: 'Iron Title', promise_deadline: '2026-03-31', promise_status: 'open',
  promise_closed_date: null,
};

const data: FederationTalks = {
  federation_id: 'f', game_date: '2026-03-06', cooldown_days: 7,
  roster: [
    { wrestler_id: 'atlas', name: 'Atlas Stone', morale: 70, contract_end: '2026-12-31', contract_talks: false,
      next_talk_date: '2026-03-08', open_promise: promise },
    { wrestler_id: 'blaze', name: 'Blaze', morale: 40, contract_end: null, contract_talks: false,
      next_talk_date: null, open_promise: null },
  ],
  titles: [{ id: 'belt', name: 'Iron Title', holder_id: 'champ' }],
  talks: [promise],
};

it('shows past talks with the reply, the outcome and the promise', async () => {
  vi.spyOn(api, 'getFederationTalks').mockResolvedValue(data);
  renderWithQuery(<BackstagePanel federationId="f" dayKey="2026-03-06" />);
  expect(await screen.findByText('“The Iron Title. I will be ready.”')).toBeDefined();
  expect(screen.getByText(/Holding you to a promise\. Morale \+8\. Promised a shot at the Iron Title by 2026-03-31: open\./))
    .toBeDefined();
});

it('waits out the week before talking to the same wrestler again', async () => {
  vi.spyOn(api, 'getFederationTalks').mockResolvedValue(data);
  renderWithQuery(<BackstagePanel federationId="f" dayKey="2026-03-06" />);
  fireEvent.change(await screen.findByLabelText('Wrestler'), { target: { value: 'atlas' } });
  expect(screen.getByText('Next talk with Atlas Stone on 2026-03-08.')).toBeDefined();
  expect((screen.getByRole('button', { name: 'Talk' }) as HTMLButtonElement).disabled).toBe(true);
});

it('holds a talk with the words typed and reloads', async () => {
  const load = vi.spyOn(api, 'getFederationTalks').mockResolvedValue(data);
  const hold = vi.spyOn(api, 'holdTalk').mockResolvedValue({ ...promise, id: 't2', wrestler_id: 'blaze' });
  renderWithQuery(<BackstagePanel federationId="f" dayKey="2026-03-06" />);
  fireEvent.change(await screen.findByLabelText('Wrestler'), { target: { value: 'blaze' } });
  fireEvent.change(screen.getByLabelText('Approach'), { target: { value: 'listen' } });
  fireEvent.change(screen.getByLabelText('What you say (optional)'), { target: { value: 'Talk to me.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Talk' }));
  await waitFor(() => expect(hold).toHaveBeenCalledWith('f', { wrestler_id: 'blaze', approach: 'listen', words: 'Talk to me.' }));
  await waitFor(() => expect(load).toHaveBeenCalledTimes(2));
});

it('needs a title picked before promising a title shot', async () => {
  vi.spyOn(api, 'getFederationTalks').mockResolvedValue(data);
  const hold = vi.spyOn(api, 'holdTalk').mockResolvedValue(promise);
  renderWithQuery(<BackstagePanel federationId="f" dayKey="2026-03-06" />);
  fireEvent.change(await screen.findByLabelText('Wrestler'), { target: { value: 'blaze' } });
  fireEvent.change(screen.getByLabelText('Approach'), { target: { value: 'promise_title_shot' } });
  const button = screen.getByRole('button', { name: 'Talk' }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Title'), { target: { value: 'belt' } });
  fireEvent.click(button);
  await waitFor(() => expect(hold).toHaveBeenCalledWith('f', {
    wrestler_id: 'blaze', approach: 'promise_title_shot', championship_id: 'belt',
  }));
});

it('shows why a talk was refused', async () => {
  vi.spyOn(api, 'getFederationTalks').mockResolvedValue(data);
  vi.spyOn(api, 'holdTalk').mockRejectedValue(new Error('You already promised Blaze a match by 2026-03-20.'));
  renderWithQuery(<BackstagePanel federationId="f" dayKey="2026-03-06" />);
  fireEvent.change(await screen.findByLabelText('Wrestler'), { target: { value: 'blaze' } });
  fireEvent.click(screen.getByRole('button', { name: 'Talk' }));
  expect((await screen.findByRole('alert')).textContent).toContain('already promised Blaze');
});
