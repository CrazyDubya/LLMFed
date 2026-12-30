// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Moveset } from '../api/client';
import MovesetPanel from './MovesetPanel';

const names = ['Powerbomb', 'Suplex', 'Bodyslam', 'Lariat', 'Uppercut', 'Dropkick', 'Armbar', 'Backbreaker'];
const set: Moveset = {
  moves: names.map(n => ({ name: n === 'Powerbomb' ? 'The Elevator' : n, move: n, kind: 'power' })), own: true, can_change: true,
  choices: { power: [...names, 'Chokeslam'] },
};

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it('only shows them to everyone else', async () => {
  vi.spyOn(api, 'getMoveset').mockResolvedValue({ ...set, can_change: false, choices: {} });
  render(<MovesetPanel wrestlerId="w1" />);
  expect(await screen.findByText('The Elevator')).toBeTruthy();
  expect(screen.getByText('Powerbomb, power')).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
});

it('swaps and names a move, and keeps a given name through a swap', async () => {
  vi.spyOn(api, 'getMoveset').mockResolvedValue(set);
  const save = vi.spyOn(api, 'setMoveset').mockResolvedValue(set);
  render(<MovesetPanel wrestlerId="w1" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Change moves' }));
  fireEvent.change(screen.getByLabelText('Move 1'), { target: { value: 'Chokeslam' } });
  fireEvent.change(screen.getByLabelText('Name for move 2'), { target: { value: 'Snap Judgment' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save the set' }));
  await waitFor(() => expect(save).toHaveBeenCalled());
  const sent = save.mock.calls[0][1]!;
  expect(sent[0]).toEqual({ move: 'Chokeslam', name: 'The Elevator' });
  expect(sent[1]).toEqual({ move: 'Suplex', name: 'Snap Judgment' });
  expect(await screen.findByRole('button', { name: 'Change moves' })).toBeTruthy();
});

it('says why a set was refused', async () => {
  vi.spyOn(api, 'getMoveset').mockResolvedValue(set);
  vi.spyOn(api, 'setMoveset').mockRejectedValue(new Error("Two moves can't share a name."));
  render(<MovesetPanel wrestlerId="w1" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Change moves' }));
  fireEvent.click(screen.getByRole('button', { name: 'Back to their usual moves' }));
  expect((await screen.findByRole('alert')).textContent).toBe("Two moves can't share a name.");
});
