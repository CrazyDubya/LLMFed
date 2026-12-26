// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type Contest, type ContestPage } from '../api/client';
import ContestPanel from './ContestPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const hopeful = (id: string, name: string) => ({ id, name, age: 20, style: 'brawler', out: null, score: 40 });
const contest: Contest = { federation_id: 'f', federation: 'Red', title: 'Last One Standing', status: 'on', week: 2, closes: '2026-03-16',
  started: '2026-03-02', again: '2027-03-01', challenge: { name: 'Off the top rope', tests: 'flying' }, bottom: ['a', 'b'],
  your_vote: null, saved: false, save: null, winner: null, story: ['Week 1.'], hopefuls: [hopeful('a', 'Ana'), hopeful('b', 'Bo'), hopeful('c', 'Cy')] };
const page = (contests: Contest[]): ContestPage => ({ contests, weekly_cost: 1500, hopefuls: 9, salary: 800 });
const show = (federationId?: string) => render(<MemoryRouter><ContestPanel worldId="w" federationId={federationId} /></MemoryRouter>);

it('lets a watcher vote and the promoter overrule', async () => {
  vi.spyOn(api, 'getContests').mockResolvedValue(page([contest]));
  const vote = vi.spyOn(api, 'voteInContest').mockResolvedValue(page([{ ...contest, your_vote: 'a' }]));
  const save = vi.spyOn(api, 'overruleContest').mockResolvedValue(page([{ ...contest, saved: true, save: 'b' }]));
  show();
  fireEvent.click(await screen.findByRole('button', { name: 'Keep Ana' }));
  expect(await screen.findByRole('button', { name: 'Keep Ana (your vote)' })).toBeDefined();
  expect(vote).toHaveBeenCalledWith('w', 'f', 'a');
  cleanup();
  show('f');
  fireEvent.click(await screen.findByRole('button', { name: 'Keep Bo' }));
  expect(await screen.findByText("You're keeping Bo.")).toBeDefined();
  expect(save).toHaveBeenCalledWith('f', 'b');
});

it('offers a promoter a new one and shows nobody else an empty box', async () => {
  vi.spyOn(api, 'getContests').mockResolvedValue(page([]));
  const start = vi.spyOn(api, 'startContest').mockResolvedValue(page([contest]));
  show('f');
  fireEvent.click(await screen.findByRole('button', { name: 'Open the doors' }));
  await waitFor(() => expect(start).toHaveBeenCalledWith('f', 'Win a Contract'));
  cleanup();
  const { container } = show();
  await waitFor(() => expect(container.textContent).toBe(''));
});
