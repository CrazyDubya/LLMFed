// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { AuthProvider } from '../context/AuthContext';
import LoginPage from './LoginPage';

const sent: Record<string, unknown>[] = [];

function serve(codeRequired: boolean) {
  vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
    if (url === '/game/auth/signup') return Response.json({ code_required: codeRequired });
    if (url === '/game/auth/register') {
      sent.push(JSON.parse(String(options?.body)));
      return Response.json({
        access_token: 'access', refresh_token: 'refresh', user: { id: 'u1', username: 'stephen' },
      }, { status: 201 });
    }
    throw new Error(`Unexpected call: ${url}`);
  }));
}

function openRegister() {
  render(
    <MemoryRouter initialEntries={['/login']}>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/setup" element={<p>Signed in</p>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
  fireEvent.click(screen.getByRole('button', { name: 'Register' }));
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'a@example.com' } });
  fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'stephen' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'long-enough-1' } });
}

beforeEach(() => { sent.length = 0; localStorage.clear(); });
afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

it('asks for the sign-up code when the server needs one, and keeps both tokens', async () => {
  serve(true);
  openRegister();
  fireEvent.change(await screen.findByLabelText('Sign-up code'), { target: { value: 'ringside' } });
  fireEvent.click(screen.getByRole('button', { name: 'Create Account' }));
  await screen.findByText('Signed in');
  expect(sent).toEqual([{ email: 'a@example.com', username: 'stephen', password: 'long-enough-1', signup_code: 'ringside' }]);
  expect(localStorage.getItem('token')).toBe('access');
  expect(localStorage.getItem('refreshToken')).toBe('refresh');
});

it('leaves the code out when anyone may register', async () => {
  serve(false);
  openRegister();
  await waitFor(() => expect(fetch).toHaveBeenCalledWith('/game/auth/signup', expect.anything()));
  expect(screen.queryByLabelText('Sign-up code')).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Create Account' }));
  await screen.findByText('Signed in');
  expect(sent[0]).not.toHaveProperty('signup_code');
});

it('picks a new password from a reset link and signs in', async () => {
  vi.stubGlobal('fetch', vi.fn(async (url: string, options?: RequestInit) => {
    expect(url).toBe('/game/auth/password/reset');
    sent.push(JSON.parse(String(options?.body)));
    return sent.length === 1
      ? Response.json({ message: 'That code has been used or has run out. Ask for a new one.' }, { status: 400 })
      : Response.json({ access_token: 'access', refresh_token: 'refresh', user: { id: 'u1', username: 'stephen' } });
  }));
  render(
    <MemoryRouter initialEntries={['/login#reset=abc.def']}>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/setup" element={<p>Signed in</p>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
  expect(screen.getByLabelText<HTMLInputElement>('Reset code').value).toBe('abc.def');
  expect(screen.queryByLabelText('Username')).toBeNull();
  fireEvent.change(screen.getByLabelText('New password'), { target: { value: 'long-enough-2' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save and sign in' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Ask for a new one');
  fireEvent.click(screen.getByRole('button', { name: 'Save and sign in' }));
  await screen.findByText('Signed in');
  expect(sent[1]).toEqual({ code: 'abc.def', new_password: 'long-enough-2' });
  expect(localStorage.getItem('token')).toBe('access');
});

it('offers the reset form to somebody who forgot their password', () => {
  serve(false);
  render(<MemoryRouter initialEntries={['/login']}><AuthProvider><LoginPage /></AuthProvider></MemoryRouter>);
  fireEvent.click(screen.getByRole('button', { name: 'Forgot your password?' }));
  expect(screen.getByLabelText('Reset code')).toBeTruthy();
  fireEvent.click(screen.getByRole('button', { name: 'Login' }));
  expect(screen.getByLabelText('Username')).toBeTruthy();
});
