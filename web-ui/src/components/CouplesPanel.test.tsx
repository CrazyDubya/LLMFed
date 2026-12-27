// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Couples } from '../api/client';
import CouplesPanel from './CouplesPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const ana = { id: 'a', name: 'Ana' }, bo = { id: 'b', name: 'Bo' };
const none: Couples = { most: 2, couples: [], free: [ana, bo] };
const together: Couples = { most: 2, free: [], couples: [{ a: ana, b: bo, since: '2026-03-02', weeks: 3, word: 'The crowd likes them.', rival: { id: 'c', name: 'Cal' } }] };

it('puts two people together', async () => {
  vi.spyOn(api, 'getCouples').mockResolvedValue(none);
  const pair = vi.spyOn(api, 'pairCouple').mockResolvedValue(together);
  render(<CouplesPanel federationId="f" />);
  fireEvent.change(await screen.findByLabelText('First of the couple'), { target: { value: 'a' } });
  expect(screen.getByLabelText('Second of the couple').querySelectorAll('option')).toHaveLength(2);
  fireEvent.change(screen.getByLabelText('Second of the couple'), { target: { value: 'b' } });
  fireEvent.click(screen.getByRole('button', { name: 'Put them together' }));
  await waitFor(() => expect(pair).toHaveBeenCalledWith('f', 'a', 'b'));
  expect(await screen.findByText('Ana and Bo')).toBeTruthy();
});

it('answers a rival and ends it badly', async () => {
  vi.spyOn(api, 'getCouples').mockResolvedValue(together);
  const rival = vi.spyOn(api, 'answerRival').mockResolvedValue({ ...together, couples: [{ ...together.couples[0], rival: null }] });
  const split = vi.spyOn(api, 'splitCouple').mockRejectedValue(new Error('They shook hands.'));
  const started = vi.fn();
  render(<CouplesPanel federationId="f" onStarted={started} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Make a feud of it' }));
  await waitFor(() => expect(rival).toHaveBeenCalledWith('f', 'a', true));
  await waitFor(() => expect(started).toHaveBeenCalledTimes(1));
  expect(screen.queryByText(/has eyes for/)).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Bo turns on Ana' }));
  await waitFor(() => expect(split).toHaveBeenCalledWith('f', 'b', true));
  expect((await screen.findByRole('alert')).textContent).toBe('They shook hands.');
});
