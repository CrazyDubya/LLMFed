// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type WritersRoom } from '../api/client';
import WritersRoomPanel from './WritersRoomPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const person = { id: 'q-1', name: 'Nell Vale', skill: 4, wage: 1100, taste: 'Likes grudges and writing for young talent' };
const empty: WritersRoom = { most: 3, pitches: [], staff: [], looking: [person] };
const working: WritersRoom = {
  most: 3, looking: [], staff: [{ ...person, spirits: 'flat', tired: true, resting: false, straight: 7 }],
  pitches: [{ id: 'q-1:2026-03-09', writer: 'Nell Vale', kind: 'Revenge', title: 'Ace against Bolt', beats: ['Bolt jumps Ace from behind', 'Ace gets revenge on Bolt'] }],
};

it('hires someone', async () => {
  vi.spyOn(api, 'getWriters').mockResolvedValue(empty);
  const hire = vi.spyOn(api, 'hireWriter').mockResolvedValue(working);
  render(<WritersRoomPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Hire Nell Vale' }));
  await waitFor(() => expect(hire).toHaveBeenCalledWith('f', 'q-1'));
  expect(await screen.findByText('Revenge: Ace against Bolt')).toBeTruthy();
  expect(screen.getByText(/7 weeks without a break/)).toBeTruthy();
});

it('starts a feud, and says why one was refused', async () => {
  vi.spyOn(api, 'getWriters').mockResolvedValue(working);
  const decide = vi.spyOn(api, 'answerWriterPitch').mockRejectedValueOnce(new Error('They shook hands.')).mockResolvedValue({ ...working, pitches: [] });
  const started = vi.fn();
  render(<WritersRoomPanel federationId="f" onStarted={started} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Start this feud' }));
  expect((await screen.findByRole('alert')).textContent).toBe('They shook hands.');
  expect(started).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Start this feud' }));
  await waitFor(() => expect(started).toHaveBeenCalled());
  expect(decide).toHaveBeenLastCalledWith('f', 'q-1:2026-03-09', true);
  expect(screen.queryByText('Revenge: Ace against Bolt')).toBeNull();
});

it('gives a week off', async () => {
  vi.spyOn(api, 'getWriters').mockResolvedValue(working);
  const rest = vi.spyOn(api, 'restWriter').mockResolvedValue({ ...working, staff: [{ ...working.staff[0], resting: true }] });
  render(<WritersRoomPanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Give a week off' }));
  await waitFor(() => expect(rest).toHaveBeenCalledWith('f', 'q-1', true));
  expect(await screen.findByRole('button', { name: 'Off next week' })).toBeTruthy();
});
