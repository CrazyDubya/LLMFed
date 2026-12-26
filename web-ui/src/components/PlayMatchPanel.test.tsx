// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type PlayMatchView } from '../api/client';
import PlayMatchPanel from './PlayMatchPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const match = { id: 'm1', show: 'Friday Fight', date: '2026-01-02', opponents: ['Bolt'], stipulation: null };
const first: PlayMatchView = {
  match, beats: [], done: false, edge: 0, crowd: 0, momentum: 0, stars: 0, beats_total: 5,
  next: { key: 'opening', title: 'The opening', text: 'The bell rings. How do you start?', calls: [
    { key: 'lock_up', label: 'Lock up and out-wrestle them', chance: 62 },
    { key: 'feel_out', label: 'Feel them out', chance: null },
  ] },
};

it('keeps picks sealed until the other player has made theirs', async () => {
  const pick = { beat: 'opening', title: 'The opening', call: 'fly', label: 'Take to the air early', edge: 0, crowd: 0 };
  vi.spyOn(api, 'getPlayMatch').mockResolvedValue({
    ...first, with: { wrestler_id: 'b', name: 'Bolt', picked: 1 },
    beats: [{ ...pick, success: true, line: 'It works, and Bolt is reeling.', theirs: 'Sell it', together: 'You set each other up perfectly.' },
      { ...pick, beat: 'heat', title: 'The heat', success: null, sealed: true, line: 'Sealed until Bolt picks theirs.' }],
  });
  renderWithQuery(<PlayMatchPanel worldId="w" wrestlerId="s" />);
  expect(await screen.findByText(/Bolt is a player too, and has picked 1 of 5/)).toBeTruthy();
  expect(screen.getByText('They picked: Sell it. You set each other up perfectly.')).toBeTruthy();
  expect(screen.getByText('Sealed until Bolt picks theirs.')).toBeTruthy();
});

it('waits for a tag partner whose call is next', async () => {
  vi.spyOn(api, 'getPlayMatch').mockResolvedValue({ ...first, partner: 'Bo', wait_for: 'Bo', beats: [
    { beat: 'opening', title: 'The opening', call: 'brawl', label: 'Brawl', success: true, edge: 1, crowd: 1, line: 'It works.', by: 'Ace' }] });
  renderWithQuery(<PlayMatchPanel worldId="w" wrestlerId="s" />);
  expect(await screen.findByText("The opening is Bo's to call.")).toBeTruthy();
  expect(screen.getByRole('listitem').textContent).toContain('Ace: Brawl.');
  expect(screen.queryByRole('button')).toBeNull();
});

it('shows nothing without a booked match', async () => {
  vi.spyOn(api, 'getPlayMatch').mockResolvedValue({ match: null });
  const { container } = renderWithQuery(<PlayMatchPanel worldId="w" wrestlerId="s" />);
  await waitFor(() => expect(api.getPlayMatch).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});

it('makes a call and shows how it went', async () => {
  vi.spyOn(api, 'getPlayMatch').mockResolvedValue(first);
  const after: PlayMatchView = {
    ...first, edge: 1,
    beats: [{ beat: 'opening', title: 'The opening', call: 'lock_up', label: 'Lock up and out-wrestle them',
      success: true, edge: 1, crowd: 0, line: 'It works, and Bolt is reeling.' }],
    next: { key: 'heat', title: 'The heat', text: 'Bolt cuts you off and takes control.', calls: [
      { key: 'sell', label: 'Sell it', chance: 55 }] },
  };
  const call = vi.spyOn(api, 'callMatchBeat').mockResolvedValue(after);
  renderWithQuery(<PlayMatchPanel worldId="w" wrestlerId="s" />);
  expect(await screen.findByText(/vs Bolt at Friday Fight/)).toBeTruthy();
  expect(screen.getByRole('button', { name: /Feel them out · safe/ })).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: /Lock up and out-wrestle them · 62% to work/ }));
  await waitFor(() => expect(call).toHaveBeenCalledWith('w', 's', 'm1', 'lock_up'));
  expect(await screen.findByText('It works, and Bolt is reeling.')).toBeTruthy();
  expect(screen.getByText('Bolt cuts you off and takes control.')).toBeTruthy();
});

it('sums up a fully called match', async () => {
  vi.spyOn(api, 'getPlayMatch').mockResolvedValue({ ...first, next: null, done: true, momentum: 9, stars: 0.2 });
  renderWithQuery(<PlayMatchPanel worldId="w" wrestlerId="s" />);
  expect(await screen.findByText(/You go in with \+9 momentum/)).toBeTruthy();
});
