// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type PlayerTeamView } from '../api/client';
import PlayerTeamPanel from './PlayerTeamPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const none: PlayerTeamView = { team: null, offers: [], choices: [] };
const team = { id: 't', name: 'The Pair', partner: 'Bo', with_player: true, chemistry: 34, wins: 2, losses: 1, can_train_from: null };

it('asks another player, and says why some can not be asked', async () => {
  vi.spyOn(api, 'getPlayerTeam').mockResolvedValue({ ...none, choices: [
    { wrestler_id: 'bo', name: 'Bo', why_not: null }, { wrestler_id: 'far', name: 'Far', why_not: 'Different promotions.' }] });
  const ask = vi.spyOn(api, 'askPartner').mockResolvedValue({ ...none, offers: [{ id: 'o', from: 'Ace', to: 'Bo', yours: true }] });
  render(<PlayerTeamPanel worldId="w" wrestlerId="ace" />);
  fireEvent.change(await screen.findByLabelText('Ask another player to team up'), { target: { value: 'bo' } });
  expect(screen.getByText('Far: Different promotions.')).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }));
  expect(await screen.findByText('You asked Bo to team up.')).toBeDefined();
  expect(ask).toHaveBeenCalledWith('w', 'ace', 'bo');
});

it('says yes to an offer, trains, and asks before leaving', async () => {
  vi.spyOn(api, 'getPlayerTeam').mockResolvedValue({ ...none, offers: [{ id: 'o', from: 'Bo', to: 'Ace', yours: false }] });
  const yes = vi.spyOn(api, 'answerPartner').mockResolvedValue({ ...none, team });
  vi.spyOn(api, 'trainTeam').mockResolvedValue({ ...none, team: { ...team, chemistry: 38, can_train_from: '2026-03-09' } });
  const leave = vi.spyOn(api, 'leaveTeam').mockResolvedValue(none);
  const { container } = render(<PlayerTeamPanel worldId="w" wrestlerId="ace" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Team up' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Train together' }));
  expect((await screen.findByRole('button', { name: 'Train together again from 2026-03-09' }) as HTMLButtonElement).disabled).toBe(true);
  expect(yes).toHaveBeenCalledWith('w', 'ace', 'o', true);
  fireEvent.click(screen.getByRole('button', { name: 'Leave the team' }));
  expect(leave).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Yes, end the team' }));
  await waitFor(() => expect(container.textContent).toBe(''));
});
