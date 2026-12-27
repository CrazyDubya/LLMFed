// @vitest-environment jsdom
import { useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type DreamPick, type Supercard } from '../api/client';
import DreamCard from './DreamCard';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const pick = (id: string): DreamPick => ({ match_type: 'singles', entrants: [{ source: 'world:w', wrestler_id: id }] });
const start = ['A vs B', 'C vs D', 'E vs F'].map(line => ({ line, pick: pick(line[0]) }));

function Host() {
  const [card, setCard] = useState(start);
  return <DreamCard worldId="w" card={card} onChange={setCard} onOpen={() => {}} />;
}

it('reorders the card, runs it, and shows the rating and the crowd', async () => {
  const run = vi.spyOn(api, 'runSupercard').mockResolvedValue({ rating: 4.1, flow: 0.5, crowd: 80000, stadium: 80000, matches: [] } as Supercard);
  render(<Host />);
  fireEvent.click(screen.getByRole('button', { name: 'Move A vs B later' }));
  fireEvent.click(screen.getByRole('button', { name: 'Run the supercard' }));
  expect(await screen.findByText('4.1 stars in front of 80,000, a sellout')).toBeDefined();
  expect(run.mock.calls[0][1].map(m => m.entrants[0].wrestler_id)).toEqual(['C', 'A', 'E']);
});

it('needs three matches', () => {
  render(<DreamCard worldId="w" card={start.slice(0, 1)} onChange={() => {}} onOpen={() => {}} />);
  expect((screen.getByRole('button', { name: 'Add 2 more to run it' }) as HTMLButtonElement).disabled).toBe(true);
});
