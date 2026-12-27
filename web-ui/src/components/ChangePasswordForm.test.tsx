// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { AuthProvider } from '../context/AuthContext';
import ChangePasswordForm from './ChangePasswordForm';

afterEach(() => { cleanup(); localStorage.clear(); vi.unstubAllGlobals(); });

it('changes the password, keeps this browser signed in and says when the old one is wrong', async () => {
  const sent: unknown[] = [];
  localStorage.setItem('token', 'old');
  vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
    if (url === '/game/auth/me') return Response.json({ id: 'u1', username: 'stephen' });
    expect(url).toBe('/game/auth/password');
    sent.push(JSON.parse(String(options?.body)));
    return sent.length === 1
      ? Response.json({ message: "That isn't your current password" }, { status: 400 })
      : Response.json({ access_token: 'new', refresh_token: 'new-refresh', user: { id: 'u1', username: 'stephen' } });
  }));
  render(<AuthProvider><ChangePasswordForm onClose={() => {}} /></AuthProvider>);
  fireEvent.change(screen.getByLabelText('Current password'), { target: { value: 'wrong' } });
  fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'long-enough-2' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  expect((await screen.findByRole('alert')).textContent).toBe("That isn't your current password");
  expect(localStorage.getItem('token')).toBe('old');

  fireEvent.change(screen.getByLabelText('Current password'), { target: { value: 'long-enough-1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  expect((await screen.findByText('Your password is changed.'))).toBeTruthy();
  expect(sent[1]).toEqual({ current_password: 'long-enough-1', new_password: 'long-enough-2' });
  expect([localStorage.getItem('token'), localStorage.getItem('refreshToken')]).toEqual(['new', 'new-refresh']);
});
