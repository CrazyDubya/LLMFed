// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { api, ApiError, type Player, type User } from '../api/client';
import { readHotSeat } from '../utils/hotSeat';
import HotSeatGate from './HotSeatGate';
import HotSeatPanel from './HotSeatPanel';

const user = { id: 'u1', username: 'ana' } as User;
vi.mock('../context/AuthContext', () => ({ useAuth: () => ({ user }) }));

beforeEach(() => {
  localStorage.clear();
  localStorage.setItem('token', 't1');
  localStorage.setItem('worldId', 'w');
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const them = { access_token: 't2', user: { id: 'u2', username: 'bea', display_name: 'Bea' } as User };
const fill = () => {
  fireEvent.change(screen.getByLabelText('Their username'), { target: { value: 'bea ' } });
  fireEvent.change(screen.getByLabelText('Their password'), { target: { value: 'pw' } });
  fireEvent.click(screen.getByRole('button', { name: 'Give them a seat' }));
};

it('seats somebody, passes the device under a cover and hides the page meanwhile', async () => {
  const login = vi.spyOn(api, 'login').mockResolvedValue(them);
  const player = vi.spyOn(api, 'getMyPlayer').mockResolvedValue({ id: 'p2', player_type: 'promoter', federation_id: 'f2' } as Player);
  const seated = vi.fn();
  const { unmount } = render(<HotSeatPanel worldId="w" onSeated={seated} />);
  fill();
  await waitFor(() => expect(seated).toHaveBeenCalled());
  expect(login).toHaveBeenCalledWith({ username: 'bea', password: 'pw' });
  expect(player).toHaveBeenCalledWith('w', 't2');
  expect((screen.getByLabelText('Their password') as HTMLInputElement).value).toBe('');
  unmount();

  const reload = vi.fn();
  const first = render(<HotSeatGate onReload={reload}><p>Secret plans</p></HotSeatGate>);
  expect(screen.getByText("ana's turn")).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Pass to Bea' }));
  expect(reload).toHaveBeenCalled();
  expect(localStorage.getItem('token')).toBe('t2');
  first.unmount(); // the page loads afresh

  render(<HotSeatGate><p>Secret plans</p></HotSeatGate>);
  expect(screen.queryByText('Secret plans')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: "I'm Bea" }));
  expect(screen.getByText('Secret plans')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Stop sharing' }));
  expect(readHotSeat()).toBeNull();
  expect(screen.getByText('Secret plans')).toBeTruthy();
  expect(localStorage.getItem('token')).toBe('t2');
});

it('needs somebody else who is already in the world', async () => {
  vi.spyOn(api, 'login').mockResolvedValueOnce({ access_token: 't1', user }).mockResolvedValue(them);
  vi.spyOn(api, 'getMyPlayer').mockRejectedValue(new ApiError(404, 'No player'));
  render(<HotSeatPanel worldId="w" onSeated={vi.fn()} />);
  fill();
  expect((await screen.findByRole('alert')).textContent).toMatch(/needs their own account/);
  fill();
  await waitFor(() => expect(screen.getByRole('alert').textContent).toMatch(/have to join this world first/));
  expect(readHotSeat()).toBeNull();
});
