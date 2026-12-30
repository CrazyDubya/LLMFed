// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type PressView } from '../api/client';
import PressPanel from './PressPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const NO = { key: 'no_comment', label: 'No comment' };

const base: PressView = {
  reporters: [
    { id: 'r1', name: 'Dutch Kowalczyk', outlet: 'The Ringside Ledger', style: 'insider', credibility: 55,
      attitude: 10, mood: 'neutral', source: 40, takes_leaks: true },
    { id: 'r4', name: 'Benny Ruiz', outlet: 'The Cheap Seats', style: 'hater', credibility: 45,
      attitude: -50, mood: 'hostile', source: 20, takes_leaks: false },
  ],
  conferences: [{
    id: 'c1', show_id: 's1', show_name: 'Spring Slam', game_date: '2026-04-05', expires_date: '2026-04-08',
    status: 'open', answers: {}, effects: [],
    questions: [
      { id: 'main', text: 'Ace won the main event. What next?', reporter: 'Marla Quince', outlet: 'Turnbuckle Wire',
        choices: [{ key: 'put_over', label: "They're the future of this company" }, NO] },
      { id: 'heckle', text: 'Is the company in trouble?', reporter: 'Benny Ruiz', outlet: 'The Cheap Seats',
        choices: [{ key: 'fire_back', label: 'Write what you want' }, NO] },
    ],
  }],
  scoops: [{ id: 'x', reporter: 'Dutch Kowalczyk', outlet: 'The Ringside Ledger', claim: 'Money is tight at NWF',
    game_date: '2026-04-01', resolves_by: '2026-05-01', status: 'pending', stance: 'denied' }],
  leak: { available: true, next_date: null },
};

it('answers the press conference with the choices you pick', async () => {
  vi.spyOn(api, 'getPress').mockResolvedValue(base);
  const done: PressView = {
    ...base,
    conferences: [{ ...base.conferences[0], status: 'answered', effects: ['Ace: morale +5, popularity +1'] }],
  };
  const answer = vi.spyOn(api, 'answerPress').mockResolvedValue(done);
  renderWithQuery(<PressPanel worldId="w" />);
  fireEvent.click(await screen.findByLabelText("They're the future of this company"));
  fireEvent.click(screen.getByRole('button', { name: 'Give your answers' }));
  await waitFor(() => expect(answer).toHaveBeenCalledWith('w', 'c1', { main: 'put_over' }));
  expect(await screen.findByText('Ace: morale +5, popularity +1')).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Give your answers' })).toBeNull();
});

it('leaks only to writers who take your call, once a week', async () => {
  vi.spyOn(api, 'getPress').mockResolvedValue(base);
  const leak = vi.spyOn(api, 'leakToPress').mockResolvedValue({
    ...base, leak: { available: false, next_date: '2026-04-12' },
  });
  renderWithQuery(<PressPanel worldId="w" />);
  const buttons = await screen.findAllByRole('button', { name: 'Leak a story' });
  expect(buttons).toHaveLength(1);
  fireEvent.click(buttons[0]);
  await waitFor(() => expect(leak).toHaveBeenCalledWith('w', 'r1'));
  expect(await screen.findByText(/next leak can go out on 2026-04-12/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Leak a story' })).toBeNull();
});

it('shows scoops without saying whether they are true yet', async () => {
  vi.spyOn(api, 'getPress').mockResolvedValue(base);
  renderWithQuery(<PressPanel worldId="w" />);
  expect(await screen.findByText('Money is tight at NWF')).toBeTruthy();
  expect(screen.getByText(/unconfirmed · you denied it/)).toBeTruthy();
});

it('shows an error from the server', async () => {
  vi.spyOn(api, 'getPress').mockResolvedValue(base);
  vi.spyOn(api, 'answerPress').mockRejectedValue(new Error('That press conference is over'));
  renderWithQuery(<PressPanel worldId="w" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Give your answers' }));
  expect((await screen.findByRole('alert')).textContent).toContain('over');
});
