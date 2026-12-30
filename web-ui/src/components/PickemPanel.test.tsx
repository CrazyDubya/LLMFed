// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type PickemCard, type PickemHome } from '../api/client';
import PickemPanel from './PickemPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const home: PickemHome = {
  upcoming: [{ show_id: 's1', name: 'Weekly TV', game_date: '2026-03-02', matches: 1, picked: 0, you_book_it: false }],
  leaders: [
    { rank: 1, name: 'Rival', is_you: false, points: 3, right: 2, wrong: 0, upsets: 1, accuracy: 1 },
    { rank: 2, name: 'Fan', is_you: true, points: 1, right: 1, wrong: 1, upsets: 0, accuracy: 0.5 },
  ],
  you: { rank: 2, name: 'Fan', is_you: true, points: 1, right: 1, wrong: 1, upsets: 0, accuracy: 0.5 },
  players: 2,
};

const card = (picked: string | null): PickemCard => ({
  show_id: 's1', name: 'Weekly TV', game_date: '2026-03-02', status: 'open', you_book_it: false,
  points_right: 1, points_underdog: 2,
  matches: [{
    match_id: 'm1', match_type: 'singles', is_title_match: false, stipulation: null, open: true,
    sides: [
      [{ wrestler_id: 'a', name: 'Ace', won: null, picks: picked ? 1 : null }],
      [{ wrestler_id: 'b', name: 'Bolt', won: null, picks: picked ? 0 : null }],
    ],
    your_pick: picked ? { wrestler_id: picked, underdog: false, result: null, points: 0 } : null,
  }],
});

it('shows the leaderboard and your place', async () => {
  vi.spyOn(api, 'getPickem').mockResolvedValue(home);
  renderWithQuery(<PickemPanel worldId="w1" />);
  expect(await screen.findByText('You: #2 of 2, 1 pts')).toBeTruthy();
  expect(screen.getByText('1. Rival')).toBeTruthy();
});

it('opens a show and makes a pick', async () => {
  vi.spyOn(api, 'getPickem').mockResolvedValue(home);
  vi.spyOn(api, 'getPickemCard').mockResolvedValue(card(null));
  const make = vi.spyOn(api, 'makePick').mockResolvedValue(card('a'));
  renderWithQuery(<PickemPanel worldId="w1" />);
  fireEvent.click(await screen.findByRole('button', { name: /Weekly TV/ }));
  fireEvent.click(await screen.findByRole('button', { name: 'Ace' }));
  await waitFor(() => expect(make).toHaveBeenCalledWith('w1', 's1', 'm1', 'a'));
  const ace = await screen.findByRole('button', { name: 'Ace (1)' });
  expect(ace.getAttribute('aria-pressed')).toBe('true');
});

it('updates the upcoming picked count after making or changing a pick', async () => {
  vi.spyOn(api, 'getPickem').mockResolvedValue(home);
  vi.spyOn(api, 'getPickemCard').mockResolvedValue(card(null));
  vi.spyOn(api, 'makePick').mockResolvedValueOnce(card('a')).mockResolvedValueOnce(card('b'));
  renderWithQuery(<PickemPanel worldId="w1" />);

  fireEvent.click(await screen.findByRole('button', { name: /Weekly TV.*0\/1 picked/ }));
  fireEvent.click(await screen.findByRole('button', { name: 'Ace' }));
  expect(await screen.findByRole('button', { name: /Weekly TV.*1\/1 picked/ })).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: 'Bolt (0)' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Bolt (0)' }).getAttribute('aria-pressed')).toBe('true'));
  expect(screen.getByRole('button', { name: /Weekly TV.*1\/1 picked/ })).toBeTruthy();
});

it('updates the upcoming picked count after clearing a pick', async () => {
  vi.spyOn(api, 'getPickem').mockResolvedValue({
    ...home, upcoming: [{ ...home.upcoming[0], picked: 1 }],
  });
  vi.spyOn(api, 'getPickemCard').mockResolvedValueOnce(card('a')).mockResolvedValueOnce(card(null));
  const clear = vi.spyOn(api, 'clearPick').mockResolvedValue(undefined);
  renderWithQuery(<PickemPanel worldId="w1" />);

  fireEvent.click(await screen.findByRole('button', { name: /Weekly TV.*1\/1 picked/ }));
  fireEvent.click(await screen.findByRole('button', { name: 'Ace (1)' }));
  await waitFor(() => expect(clear).toHaveBeenCalledWith('w1', 's1', 'm1'));
  expect(await screen.findByRole('button', { name: /Weekly TV.*0\/1 picked/ })).toBeTruthy();
});

it('stays hidden when pick\'em fails to load', async () => {
  vi.spyOn(api, 'getPickem').mockResolvedValue([] as unknown as PickemHome);
  const { container } = renderWithQuery(<PickemPanel worldId="w1" />);
  await waitFor(() => expect(api.getPickem).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});
