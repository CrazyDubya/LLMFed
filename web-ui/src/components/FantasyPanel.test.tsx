// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Fantasy } from '../api/client';
import FantasyPanel from './FantasyPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const view: Fantasy = {
  year: '2026', size: 2, cap: 100, drafted: false, can_pick: true, next_swap: null, board: [], champions: [{ year: '2025', name: 'The Romantic', points: 90 }],
  scoring: { win: 3, appearance: 1, classic: 2, title: 10 },
  choices: [
    { id: 'a', name: 'Ace', price: 70, promotion: 'WAR', hurt: false }, { id: 'b', name: 'Bolt', price: 40, promotion: 'WAR', hurt: true },
    { id: 'c', name: 'Cole', price: 30, promotion: 'WAR', hurt: false },
  ],
};
const show = () => render(<MemoryRouter><FantasyPanel worldId="w" /></MemoryRouter>);

it('drafts a team under the cap', async () => {
  vi.spyOn(api, 'getFantasy').mockResolvedValue(view);
  const draft = vi.spyOn(api, 'draftFantasy').mockResolvedValue({
    ...view, drafted: true, can_pick: false, next_swap: '2026-04-01',
    board: [{ name: 'Mine', points: 7, you: true, pundit: false, picks: [{ id: 'a', name: 'Ace', points: 7, left: null, price: 70 }] }],
  });
  show();
  const send = await screen.findByRole('button', { name: 'Draft this team' }) as HTMLButtonElement;
  fireEvent.change(screen.getByLabelText('Pick 1'), { target: { value: 'a' } });
  fireEvent.change(screen.getByLabelText('Pick 2'), { target: { value: 'b' } });
  expect(screen.getByText('110 of 100 used')).toBeTruthy();
  expect(send.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Pick 2'), { target: { value: 'c' } });
  fireEvent.click(send);
  await waitFor(() => expect(draft).toHaveBeenCalledWith('w', ['a', 'c'], ''));
  expect(await screen.findByText('1. Mine')).toBeTruthy();
  expect(screen.getByText('You can swap one again from 2026-04-01.')).toBeTruthy();
});

it('swaps one', async () => {
  const drafted: Fantasy = {
    ...view, drafted: true,
    board: [{ name: 'Mine', points: 7, you: true, pundit: false, picks: [
      { id: 'a', name: 'Ace', points: 7, left: null, price: 70 }, { id: 'b', name: 'Bolt', points: 0, left: '2026-02-01', price: 40 }] }],
  };
  vi.spyOn(api, 'getFantasy').mockResolvedValue(drafted);
  const swap = vi.spyOn(api, 'swapFantasy').mockRejectedValue(new Error('The cap is 100.'));
  show();
  const leaving = await screen.findByLabelText('Who leaves');
  expect(leaving.querySelectorAll('option')).toHaveLength(2);
  fireEvent.change(leaving, { target: { value: 'a' } });
  fireEvent.change(screen.getByLabelText('Who comes in'), { target: { value: 'c' } });
  fireEvent.click(screen.getByRole('button', { name: 'Swap' }));
  await waitFor(() => expect(swap).toHaveBeenCalledWith('w', 'a', 'c'));
  expect((await screen.findByRole('alert')).textContent).toBe('The cap is 100.');
});
