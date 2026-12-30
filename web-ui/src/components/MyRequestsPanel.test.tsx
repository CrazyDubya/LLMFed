// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type WrestlerIntent } from '../api/client';
import MyRequestsPanel from './MyRequestsPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const denied: WrestlerIntent = {
  id: 'i1', world_id: 'w', federation_id: 'f', wrestler_id: 'me', wrestler_name: 'Me',
  intent_type: 'challenge', target_wrestler_id: 'atlas', target_wrestler_name: 'Atlas Stone', championship_id: null,
  payload: { stipulation: 'Steel Cage' }, source: 'player', status: 'denied', created_date: '2026-03-02',
  resolved_date: '2026-03-03', resolution_note: 'Not this month',
};

it('shows the wrestler their requests and the booker answers', async () => {
  vi.spyOn(api, 'getWrestlerIntents').mockResolvedValue({ wrestler_id: 'me', intents: [denied] });
  renderWithQuery(<MyRequestsPanel worldId="w" wrestlerId="me" dayKey="2026-03-03" />);
  expect(await screen.findByText(/You want a match with Atlas Stone \(Steel Cage\)/)).toBeDefined();
  expect(screen.getByText('Turned down')).toBeDefined();
  expect(screen.getByText('Not this month')).toBeDefined();
});

it('sends a match request once per day and says when the booker sees it', async () => {
  vi.spyOn(api, 'getWrestlerIntents').mockResolvedValue({ wrestler_id: 'me', intents: [] });
  const submit = vi.spyOn(api, 'submitAction').mockResolvedValue({
    id: 'a', action_type: 'request_match', action_data: {}, status: 'pending', result: null,
    submitted_at: '', processed_at: null,
  });
  const { rerender } = renderWithQuery(<MyRequestsPanel worldId="w" wrestlerId="me" dayKey="2026-03-03" />);
  const button = await screen.findByRole('button', { name: 'Ask for a match' }) as HTMLButtonElement;
  fireEvent.click(button);
  await waitFor(() => expect(submit).toHaveBeenCalledWith('w', 'request_match', { wrestler_id: 'me' }));
  expect(await screen.findByText(/sees your match request when the day advances/)).toBeDefined();
  expect(button.disabled).toBe(true);

  rerender(<MyRequestsPanel worldId="w" wrestlerId="me" dayKey="2026-03-04" />);
  await waitFor(() => expect(button.disabled).toBe(false));
});

it('blocks a second request while one is open', async () => {
  vi.spyOn(api, 'getWrestlerIntents').mockResolvedValue({
    wrestler_id: 'me', intents: [{ ...denied, status: 'pending', resolved_date: null, resolution_note: null }],
  });
  renderWithQuery(<MyRequestsPanel worldId="w" wrestlerId="me" />);
  expect(await screen.findByText('You already have a request with the booker.')).toBeDefined();
  expect((screen.getByRole('button', { name: 'Issue an open challenge' }) as HTMLButtonElement).disabled).toBe(true);
});
