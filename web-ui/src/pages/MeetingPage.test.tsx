// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type AdvanceJob, type Meeting, type TurnStatus } from '../api/client';
import MeetingPage from './MeetingPage';

vi.mock('../context/GameContext', () => ({ useGame: () => ({ worldId: 'w', playerType: 'promoter' }) }));
vi.mock('../components/DraftCardPanel', () => ({
  default: ({ onBooked }: { onBooked: (c: unknown) => void }) => <button onClick={() => onBooked({})}>Draft my card</button>,
}));
afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const meeting = (empty: boolean): Meeting => ({
  federation_id: 'f', federation: 'Raw', week_of: '2026-03-02', until: '2026-03-09', steps: [
    { key: 'decisions', title: 'Decisions', about: 'Answers.', more: 0, items: [{ text: 'Ace is waiting.', screen: 'talent', show_id: null }] },
    { key: 'cards', title: "This week's cards", about: 'Shows.', more: 0,
      items: [{ text: empty ? 'Show: nothing booked yet.' : 'Show: 5 segments booked.', screen: 'shows', show_id: 's', empty }] },
  ],
});
const turn = (can: boolean) => ({ can_advance: can, tick_mode: 'ready' }) as TurnStatus;
const page = () => render(<MemoryRouter><MeetingPage /></MemoryRouter>);

it('goes step by step, drafts an empty card and plays the week', async () => {
  const get = vi.spyOn(api, 'getMeeting').mockResolvedValueOnce(meeting(true)).mockResolvedValue(meeting(false));
  vi.spyOn(api, 'getTurn').mockResolvedValue(turn(true));
  const start = vi.spyOn(api, 'startAdvance').mockResolvedValue({ status: 'running', days_done: 1, days_total: 7 } as AdvanceJob);
  page();
  expect(await screen.findByText('Ace is waiting.')).toBeDefined();
  expect(screen.getByRole('link', { name: 'Open Talent Offers' }).getAttribute('href')).toBe('/promoter/talent-offers');
  fireEvent.click(screen.getByRole('button', { name: "Next: This week's cards" }));
  fireEvent.click(screen.getByRole('button', { name: 'Draft my card' }));
  expect(await screen.findByText('Show: 5 segments booked.')).toBeDefined();
  expect(get).toHaveBeenCalledTimes(2);
  fireEvent.click(screen.getByRole('button', { name: 'On to the week' }));
  fireEvent.click(screen.getByRole('button', { name: 'Play the week' }));
  expect((await screen.findByRole('status')).textContent).toContain('Day 1 of 7');
  expect(start).toHaveBeenCalledWith('w', { days: 7 });
});

it('leaves the day to the group in a shared world', async () => {
  vi.spyOn(api, 'getMeeting').mockResolvedValue(meeting(false));
  vi.spyOn(api, 'getTurn').mockResolvedValue(turn(false));
  page();
  fireEvent.click(await screen.findByRole('button', { name: '3. Play the week' }));
  expect(screen.getByRole('link', { name: 'Mark yourself ready' }).getAttribute('href')).toBe('/promoter/world');
  expect(screen.queryByRole('button', { name: 'Play the week' })).toBeNull();
});
