// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type BakeOff } from '../api/client';
import BakeOffPanel from './BakeOffPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const idle: BakeOff = {
  federation_id: 'f', weeks: 13, job: null, result: null,
  bookers: [{ key: 'workrate', label: 'The purist', blurb: 'Clean.' }, { key: 'hardcore', label: 'The chaos booker', blurb: 'Messy.' },
    { key: 'storyline', label: 'The storyteller', blurb: 'Big names.' }],
};
const row = { shows: 9, rating: 3.4, fans: 41000, money: -2500, prestige: 2, popularity: -1.5, points: 3, best_at: ['fans'],
  booker: 'hardcore', label: 'The chaos booker', best_match: { who: 'Ace vs Bo', stars: 4.5, show: 'Raw' } };

it('starts with the bookers you tick and shows how far along it is', async () => {
  vi.spyOn(api, 'getBakeOff').mockResolvedValue(idle);
  const job = { status: 'running' as const, bookers: ['workrate', 'hardcore'], started_on: '2026-03-02', now: 'The purist',
    days_done: 12, days_total: 182 };
  const start = vi.spyOn(api, 'startBakeOff').mockImplementation(async () => {
    vi.mocked(api.getBakeOff).mockResolvedValue({ ...idle, job });
    return { ...idle, job };
  });
  render(<BakeOffPanel federationId="f" />);
  fireEvent.click(await screen.findByLabelText(/The storyteller/));
  fireEvent.click(screen.getByRole('button', { name: 'Start the bake-off' }));
  expect(await screen.findByText('The purist has the book. Day 12 of 182.')).toBeDefined();
  expect(start).toHaveBeenCalledWith('f', ['workrate', 'hardcore']);
});

it('needs two bookers, and shows the last scoreboard', async () => {
  vi.spyOn(api, 'getBakeOff').mockResolvedValue({ ...idle, result: { started_on: '2026-03-02', weeks: 13, rows: [row] } });
  render(<BakeOffPanel federationId="f" />);
  expect((await screen.findByTestId('bake-off-row')).textContent)
    .toBe('The chaos bookerBest: Ace vs Bo (4.50★)3.40★41,000-$2,500+2-1.5');
  expect(screen.getByText('The chaos booker came out on top over 13 weeks from 2026-03-02.')).toBeDefined();
  fireEvent.click(screen.getByLabelText(/The storyteller/));
  fireEvent.click(screen.getByLabelText(/The purist/));
  expect((screen.getByRole('button', { name: 'Start the bake-off' }) as HTMLButtonElement).disabled).toBe(true);
});
