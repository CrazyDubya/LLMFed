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
