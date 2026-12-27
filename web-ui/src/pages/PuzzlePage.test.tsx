// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Puzzle } from '../api/client';
import PuzzlePage from './PuzzlePage';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const game: Puzzle = {
  day: '2026-12-25', matches: 5, left: 1, rules: ['Wrestler 1 is hurt.'], streak: 3, board: [], best_found: null, goes: [],
  roster: Array.from({ length: 12 }, (_, i) => ({
    id: `p${i + 1}`, name: `Wrestler ${i + 1}`, gender: 'male', best: 'power', popularity: 50, alignment: 'heel', condition: 100, weight_kg: 100, seed: i,
  })),
};
const show = () => render(<MemoryRouter><PuzzlePage /></MemoryRouter>);

it('books the card and shows the score', async () => {
  vi.spyOn(api, 'getPuzzle').mockResolvedValue(game);
  const card = [['p2', 'p3'], ['p4', 'p5'], ['p6', 'p7'], ['p8', 'p9'], ['p10', 'p11']];
  const play = vi.spyOn(api, 'playPuzzle').mockResolvedValue({
    ...game, left: 0, goes: [{ score: 712, card, parts: { matches: 450, crowd: 142, story: 120 }, ratings: [3, 3.1, 3.2, 3.3, 4], flow: 0.5 }],
    board: [{ name: 'ana', you: true, score: 712, goes: 1 }], best_found: { score: 801, card },
  });
  show();
  const run = await screen.findByRole('button', { name: 'Run the show (1 go left)' }) as HTMLButtonElement;
  expect(run.disabled).toBe(true);
  expect(screen.getByText('Wrestler 1 is hurt.')).toBeTruthy();
  const picks = screen.getAllByRole('combobox');
  card.flat().forEach((id, i) => fireEvent.change(picks[i], { target: { value: id } }));
  fireEvent.click(run);
  await waitFor(() => expect(play).toHaveBeenCalledWith(card));
  expect(await screen.findAllByText('712')).toHaveLength(2);
  expect(screen.getByText(/The best card we found scores 801/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: /Run the show/ })).toBeNull();
});

it('says which problem a card ignores', async () => {
  vi.spyOn(api, 'getPuzzle').mockResolvedValue(game);
  vi.spyOn(api, 'playPuzzle').mockRejectedValue(new Error('Wrestler 1 is hurt.'));
  show();
  await screen.findByRole('button', { name: /Run the show/ });
  screen.getAllByRole('combobox').forEach((s, i) => fireEvent.change(s, { target: { value: `p${i + 1}` } }));
  fireEvent.click(screen.getByRole('button', { name: /Run the show/ }));
  expect((await screen.findByRole('alert')).textContent).toBe('Wrestler 1 is hurt.');
});
