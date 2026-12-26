// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { api, type BookerCareer, type Player } from '../api/client';
import BetweenJobs from './BetweenJobs';
import BookerPanel from './BookerPanel';

const game = vi.hoisted(() => ({ federationId: null as string | null, setGame: vi.fn() }));
vi.mock('../context/GameContext', () => ({ useGame: () => game }));

const out: BookerCareer = {
  name: 20, purse: 5000, job: null, offers: [], most: 3, past: [{ fed: 'tiny', name: 'Tiny', from: '2026-01-05', to: '2026-04-01', why: 'sacked' }],
  openings: [
    { federation_id: 'mid', promotion: 'Mid', prestige: 45, wage: 1850, applied: false, barred: false },
    { federation_id: 'tiny', promotion: 'Tiny', prestige: 25, wage: 1250, applied: false, barred: true },
  ],
};
const hired: BookerCareer = { ...out, openings: [], job: { federation_id: 'mid', promotion: 'Mid', since: '2026-05-04', wage: 1850, confidence: 60, owner: 'happy with you' } };

beforeEach(() => {
  game.federationId = null;
  game.setGame.mockReset();
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

it('applies, takes the offer and moves the page to the new promotion', async () => {
  vi.spyOn(api, 'getBooker').mockResolvedValue({ career: { ...out, offers: [{ federation_id: 'mid', promotion: 'Mid', prestige: 45, wage: 1850, until: '2026-05-18' }] } });
  const apply = vi.spyOn(api, 'applyBookerJob').mockRejectedValue(new Error('3 applications at a time.'));
  const accept = vi.spyOn(api, 'acceptBookerJob').mockResolvedValue({ career: hired });
  const player = { id: 'p', federation_id: 'mid' } as Player;
  vi.spyOn(api, 'getMyPlayer').mockResolvedValue(player);
  render(<BookerPanel worldId="w" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Apply to Mid' }));
  expect((await screen.findByRole('alert')).textContent).toBe('3 applications at a time.');
  expect(apply).toHaveBeenCalledWith('w', 'mid');
  expect(screen.getByText("Won't have you back yet")).toBeTruthy();
  expect(game.setGame).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Take the job at Mid' }));
  expect(await screen.findByText(/The owner is happy with you/)).toBeTruthy();
  expect(accept).toHaveBeenCalledWith('w', 'mid');
  await waitFor(() => expect(game.setGame).toHaveBeenCalledWith('w', player));
});

it('follows a sacking even when it has nothing to show', async () => {
  game.federationId = 'tiny';
  vi.spyOn(api, 'getBooker').mockResolvedValue({ career: out });
  const player = { id: 'p', federation_id: null } as unknown as Player;
  vi.spyOn(api, 'getMyPlayer').mockResolvedValue(player);
  const { container } = render(<BookerPanel worldId="w" hidden />);
  await waitFor(() => expect(game.setGame).toHaveBeenCalledWith('w', player));
  expect(container.textContent).toBe('');
});

it('asks before you resign', async () => {
  game.federationId = 'mid';
  vi.spyOn(api, 'getBooker').mockResolvedValue({ career: hired });
  const resign = vi.spyOn(api, 'resignBookerJob').mockResolvedValue({ career: out });
  vi.spyOn(api, 'getMyPlayer').mockResolvedValue({ id: 'p' } as Player);
  render(<BookerPanel worldId="w" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Resign' }));
  expect(resign).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Yes, resign' }));
  expect(await screen.findByText('Between jobs')).toBeTruthy();
});

it('lets the days pass while you look, and says so when there is no career', async () => {
  const get = vi.spyOn(api, 'getBooker').mockResolvedValue({ career: out });
  const go = vi.spyOn(api, 'advanceWorld').mockResolvedValue({ game_date: '2026-04-08' });
  const { unmount } = render(<MemoryRouter><BetweenJobs worldId="w" onExit={() => {}} /></MemoryRouter>);
  fireEvent.click(await screen.findByRole('button', { name: 'Next Week' }));
  await waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  expect(go).toHaveBeenCalledWith('w', 7);
  unmount();
  get.mockResolvedValue({ career: null });
  render(<MemoryRouter><BetweenJobs worldId="w" onExit={() => {}} /></MemoryRouter>);
  expect(await screen.findByText(/No active game/)).toBeTruthy();
});
