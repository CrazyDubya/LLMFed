// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor, fireEvent } from '@testing-library/react';
import BotSeatsPanel from './BotSeatsPanel';
import { api, ApiError } from '../api/client';

const seat = {
  id: 'b1', name: 'Robo', federation_id: 'f1', federation_name: 'Robo Wrestling', token_hint: 'lfb_abc',
  last_used_at: null, revoked_at: null, created_at: '2026-12-12T00:00:00',
};

describe('BotSeatsPanel', () => {
  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('stays hidden from anyone who is not the host', async () => {
    vi.spyOn(api, 'listBots').mockRejectedValue(new ApiError(404, 'World not found'));
    const { container } = render(<BotSeatsPanel worldId="w1" />);
    await waitFor(() => expect(api.listBots).toHaveBeenCalled());
    await waitFor(() => expect(container.innerHTML).toBe(''));
  });

  it('lists bots and shows a new token once', async () => {
    vi.spyOn(api, 'listBots').mockResolvedValue({ max_bots: 4, uses_world_ai: false, bots: [seat] });
    vi.spyOn(api, 'addBot').mockResolvedValue({
      bot: { ...seat, id: 'b2', name: 'Booker' }, token: 'lfb_secret_token',
      connect: { header: 'X-Bot-Token', state_path: '/game/bot/me', mcp_command: 'python scripts/llmfed_mcp.py', world_id: 'w1' },
    });
    render(<BotSeatsPanel worldId="w1" />);
    expect(await screen.findByText('Robo')).toBeTruthy();
    fireEvent.change(screen.getByLabelText('AI promoter name'), { target: { value: 'Booker' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add' }));
    expect((await screen.findByTestId('bot-token')).textContent).toBe('lfb_secret_token');
    expect(api.addBot).toHaveBeenCalledWith('w1', 'Booker');
    expect(screen.getByTestId('bot-web-address').textContent).toBe(`${window.location.origin}/mcp`);
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
    fireEvent.click(screen.getByRole('button', { name: 'Copy token' }));
    await screen.findByRole('button', { name: 'Copied' });
    expect(writeText).toHaveBeenCalledWith('lfb_secret_token');
    vi.unstubAllGlobals();
    fireEvent.click(screen.getByRole('button', { name: 'Done' }));
    expect(screen.queryByTestId('bot-token')).toBeNull();
  });

  it('removes a bot and toggles the world AI setting', async () => {
    vi.spyOn(api, 'listBots').mockResolvedValue({ max_bots: 4, uses_world_ai: false, bots: [seat] });
    vi.spyOn(api, 'removeBot').mockResolvedValue({ ...seat, revoked_at: '2026-12-12T01:00:00' });
    vi.spyOn(api, 'setBotsUseWorldAI').mockResolvedValue({ uses_world_ai: true });
    render(<BotSeatsPanel worldId="w1" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove Robo' }));
    await waitFor(() => expect(api.removeBot).toHaveBeenCalledWith('w1', 'b1'));
    fireEvent.click(screen.getByRole('checkbox'));
    await waitFor(() => expect(api.setBotsUseWorldAI).toHaveBeenCalledWith('w1', true));
  });

  it('announces both initial load errors and loaded-state errors via role=alert', async () => {
    vi.spyOn(api, 'listBots').mockRejectedValueOnce(new Error('Service unavailable'));
    const { unmount } = render(<BotSeatsPanel worldId="w1" />);
    expect((await screen.findByRole('alert')).textContent).toContain('Service unavailable');
    unmount();

    vi.spyOn(api, 'listBots').mockResolvedValue({ max_bots: 4, uses_world_ai: false, bots: [seat] });
    vi.spyOn(api, 'removeBot').mockRejectedValue(new Error('Could not revoke token'));
    render(<BotSeatsPanel worldId="w1" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Remove Robo' }));
    expect((await screen.findByRole('alert')).textContent).toBe('Could not revoke token');
  });
});
