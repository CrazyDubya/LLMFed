// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type ChatChannel } from '../api/client';
import ChatChannelPanel from './ChatChannelPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const off: ChatChannel = { host: true, connected: false, service: null, kinds: [], stopped: null };
const on: ChatChannel = { host: true, connected: true, service: 'Discord', kinds: ['results'], stopped: null };

it('says nothing to a player when nothing is connected', async () => {
  const get = vi.spyOn(api, 'getChatChannel').mockResolvedValue({ ...off, host: false });
  const { container } = render(<ChatChannelPanel worldId="w" />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.innerHTML).toBe('');
});

it('tells a player where results go', async () => {
  vi.spyOn(api, 'getChatChannel').mockResolvedValue({ ...on, host: false });
  render(<ChatChannelPanel worldId="w" />);
  expect(await screen.findByText(/posts to a Discord channel its host connected/)).toBeTruthy();
  expect(screen.queryByRole('button')).toBeNull();
});

it('connects, tests and forgets the address on the page', async () => {
  vi.spyOn(api, 'getChatChannel').mockResolvedValue(off);
  const connect = vi.spyOn(api, 'connectChatChannel').mockResolvedValue(on);
  const test = vi.spyOn(api, 'testChatChannel').mockResolvedValue({ ...on, sent: false });
  render(<ChatChannelPanel worldId="w" />);
  const box = await screen.findByLabelText('Webhook address') as HTMLInputElement;
  expect(box.type).toBe('password');
  expect((screen.getByRole('button', { name: 'Connect' }) as HTMLButtonElement).disabled).toBe(true);
  fireEvent.change(box, { target: { value: ' secret ' } });
  fireEvent.click(screen.getByLabelText('New champions'));
  fireEvent.click(screen.getByRole('button', { name: 'Connect' }));
  await waitFor(() => expect(connect).toHaveBeenCalledWith('w', 'secret', ['results', 'deadlines']));
  expect(await screen.findByText('Saved.')).toBeTruthy();
  expect(box.value).toBe('');
  fireEvent.click(screen.getByRole('button', { name: 'Send a test message' }));
  await waitFor(() => expect(test).toHaveBeenCalled());
  expect(await screen.findByText("That didn't get through.")).toBeTruthy();
});
