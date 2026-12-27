// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { MemoryRouter } from 'react-router-dom';
import { api, type MyManager } from '../api/client';
import ManagerDashboard from './ManagerDashboard';

vi.mock('../components/CheckpointsPanel', () => ({ default: () => null }));
vi.mock('../components/LLMPanel', () => ({ default: () => null }));
vi.mock('../components/LiveFeed', () => ({ default: () => null }));
vi.mock('../components/MultiplayerPanel', () => ({ default: () => null }));
vi.mock('../components/NotificationBell', () => ({ default: () => null }));
vi.mock('../components/SchedulerControls', () => ({ default: () => null }));
vi.mock('../hooks/useWorldSocket', () => ({ useWorldSocket: () => ({ connected: true, eventLog: [] }) }));
vi.mock('../context/GameContext', () => ({ useGame: () => ({ worldId: 'w', playerId: 'p', playerType: 'manager', clearGame: vi.fn() }) }));

const me: MyManager = {
  manager: { id: 'm', name: 'Max', alignment: 'heel', archetype: 'corporate_suit', catchphrase: null, mic_skill: 60, charisma: 60, cunning: 50, interference_skill: 35 },
  money: 2000, earned: 0, standing: 15, room: 2, clients: [], waiting: [],
  lesson: { cost: 1500, wait: 0, skills: ['mic_skill', 'charisma', 'cunning', 'interference_skill'] },
  cut: { min: 5, max: 25, fair: 10 }, log: [],
};
const ana = { id: 'ana', name: 'Ana', popularity: 20, morale: 60, alignment: 'face', promotion: 'Apex', titles: ['Belt'],
  contract_ends: null, cut: 10, weekly: 200, played: false, bond: 50, talk_in: 0, pitch_in: 3 };

beforeEach(() => {
  vi.spyOn(api, 'getWorld').mockResolvedValue({ id: 'w', name: 'W', current_game_date: '2026-03-02' } as Awaited<ReturnType<typeof api.getWorld>>);
  vi.spyOn(api, 'getProspects').mockResolvedValue([
    { id: 'ana', name: 'Ana', popularity: 20, alignment: 'face', mic_skill: 20, promotion: 'Apex', played: false, odds: 'likely', ask_in: 0 }]);
});
afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const open = () => render(<MemoryRouter><ManagerDashboard /></MemoryRouter>);

it('signs a first client for the cut you name', async () => {
  vi.spyOn(api, 'getMyManager').mockResolvedValue(me);
  const ask = vi.spyOn(api, 'approachClient').mockResolvedValue({ text: 'Ana signed with you for 12%.', me: { ...me, clients: [ana] } });
  open();
  fireEvent.change(await screen.findByLabelText(/Your cut/), { target: { value: '12' } });
  fireEvent.click(await screen.findByRole('button', { name: 'Make an offer' }));
  expect(await screen.findByText('Ana signed with you for 12%.')).toBeDefined();
  expect(ask).toHaveBeenCalledWith('w', 'ana', 12);
  expect(screen.getByText('Your clients (1 of 2)')).toBeDefined();
});

it('speaks for a client and waits to push again', async () => {
  vi.spyOn(api, 'getMyManager').mockResolvedValue({ ...me, clients: [ana] });
  const talk = vi.spyOn(api, 'talkForClient').mockResolvedValue({ text: 'You spoke for Ana.', reason: 'Named the rival.', me: { ...me, clients: [{ ...ana, talk_in: 7 }] } });
  open();
  expect((await screen.findByRole('button', { name: 'Push again in 3d' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.click(screen.getByRole('button', { name: 'Speak for them' }));
  fireEvent.change(screen.getByLabelText('What you say for Ana'), { target: { value: 'Listen up.' } });
  fireEvent.click(screen.getByRole('button', { name: 'Take the mic' }));
  expect(await screen.findByText('You spoke for Ana. Named the rival.')).toBeDefined();
  expect(talk).toHaveBeenCalledWith('w', 'ana', 'Listen up.');
});
