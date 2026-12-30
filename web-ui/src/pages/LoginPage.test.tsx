// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../context/AuthContext';
import LoginPage from './LoginPage';

const sent: Record<string, unknown>[] = [];

function serveSignup(codeRequired: boolean) {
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

function renderLogin(initialEntry: string | { pathname: string; state?: unknown } = '/login') {
  return render(
    <MemoryRouter initialEntries={[initialEntry]}>
      <AuthProvider>
        <Routes>
          <Route path="/login" element={<LoginPage />} />
          <Route path="/setup" element={<div>Setup Page</div>} />
          <Route path="/promoter" element={<div>Promoter Page</div>} />
        </Routes>
      </AuthProvider>
    </MemoryRouter>,
  );
}

function openRegister() {
  renderLogin();
  fireEvent.click(screen.getByRole('button', { name: 'Register' }));
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'a@example.com' } });
  fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'stephen' } });
  fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'long-enough-1' } });
}

beforeEach(() => {
  sent.length = 0;
  localStorage.clear();
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

describe('LoginPage', () => {
  it('renders visible labels associated with inputs and login autoComplete tokens', () => {
    renderLogin();

    const username = screen.getByLabelText('Username');
    const password = screen.getByLabelText('Password');

    expect(screen.queryByLabelText('Email')).toBeNull();
    expect(username.tagName).toBe('INPUT');
    expect(password.tagName).toBe('INPUT');
    expect(username.getAttribute('aria-label')).toBeNull();
    expect(password.getAttribute('aria-label')).toBeNull();
    expect(username.getAttribute('autocomplete')).toBe('username');
    expect(password.getAttribute('autocomplete')).toBe('current-password');

    const usernameLabel = screen.getByText('Username', { selector: 'label' });
    const passwordLabel = screen.getByText('Password', { selector: 'label' });
    expect(usernameLabel.getAttribute('for')).toBe(username.id);
    expect(passwordLabel.getAttribute('for')).toBe(password.id);
  });

  it('exposes mode toggle group semantics, type="button", aria-pressed, and register autoComplete tokens', () => {
    serveSignup(false);
    renderLogin();

    const modeGroup = screen.getByRole('group', { name: 'Authentication mode' });
    const loginButton = within(modeGroup).getByRole('button', { name: 'Login' });
    const registerButton = within(modeGroup).getByRole('button', { name: 'Register' });

    expect(loginButton.getAttribute('type')).toBe('button');
    expect(registerButton.getAttribute('type')).toBe('button');
    expect(loginButton.getAttribute('aria-pressed')).toBe('true');
    expect(registerButton.getAttribute('aria-pressed')).toBe('false');

    fireEvent.click(registerButton);

    expect(loginButton.getAttribute('aria-pressed')).toBe('false');
    expect(registerButton.getAttribute('aria-pressed')).toBe('true');

    const email = screen.getByLabelText('Email');
    const username = screen.getByLabelText('Username');
    const password = screen.getByLabelText('Password');

    expect(email.getAttribute('aria-label')).toBeNull();
    expect(email.getAttribute('autocomplete')).toBe('email');
    expect(username.getAttribute('autocomplete')).toBe('username');
    expect(password.getAttribute('autocomplete')).toBe('new-password');

    const emailLabel = screen.getByText('Email', { selector: 'label' });
    expect(emailLabel.getAttribute('for')).toBe(email.id);

    fireEvent.click(loginButton);
    expect(loginButton.getAttribute('aria-pressed')).toBe('true');
    expect(registerButton.getAttribute('aria-pressed')).toBe('false');
    expect(screen.queryByLabelText('Email')).toBeNull();
    expect(screen.getByLabelText('Password').getAttribute('autocomplete')).toBe('current-password');
  });

  it('clears stale error state when switching authentication modes', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url === '/game/auth/signup') return Response.json({ code_required: false });
      return Response.json({ message: 'Invalid credentials' }, { status: 401 });
    }));

    renderLogin();

    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'booker' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'wrong-pass' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }));

    expect((await screen.findByRole('alert')).textContent).toBe('Invalid credentials');

    fireEvent.click(screen.getByRole('button', { name: 'Register' }));
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('submits sign-in credentials and navigates to the sanitized return path', async () => {
    const fetchMock = vi.fn(async () =>
      Response.json({ access_token: 'tok-1', user: { id: 'u-1', username: 'booker' } }),
    );
    vi.stubGlobal('fetch', fetchMock);

    renderLogin({ pathname: '/login', state: { from: '/promoter' } });

    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'booker' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'secret-123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Sign In' }));

    expect(await screen.findByText('Promoter Page')).toBeDefined();
    expect(fetchMock).toHaveBeenCalledWith(
      '/game/auth/login',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({ username: 'booker', password: 'secret-123' }),
      }),
    );
  });

  it('submits registration credentials and navigates to /setup', async () => {
    const fetchMock = vi.fn(async (url: string) => {
      if (url === '/game/auth/signup') return Response.json({ code_required: false });
      return Response.json({ access_token: 'tok-2', user: { id: 'u-2', username: 'rookie' } });
    });
    vi.stubGlobal('fetch', fetchMock);

    renderLogin();

    fireEvent.click(screen.getByRole('button', { name: 'Register' }));
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'rookie@example.com' } });
    fireEvent.change(screen.getByLabelText('Username'), { target: { value: 'rookie' } });
    fireEvent.change(screen.getByLabelText('Password'), { target: { value: 'new-pass-123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create Account' }));

    expect(await screen.findByText('Setup Page')).toBeDefined();
    expect(fetchMock).toHaveBeenCalledWith(
      '/game/auth/register',
      expect.objectContaining({
        method: 'POST',
        body: JSON.stringify({
          email: 'rookie@example.com',
          username: 'rookie',
          password: 'new-pass-123',
        }),
      }),
    );
  });

  it('asks for the sign-up code when the server needs one, and keeps both tokens', async () => {
    serveSignup(true);
    openRegister();
    const signupCodeInput = await screen.findByLabelText('Sign-up code');
    expect(signupCodeInput.getAttribute('aria-label')).toBeNull();
    const signupCodeLabel = screen.getByText('Sign-up code', { selector: 'label' });
    expect(signupCodeLabel.getAttribute('for')).toBe(signupCodeInput.id);

    fireEvent.change(signupCodeInput, { target: { value: 'ringside' } });
    fireEvent.click(screen.getByRole('button', { name: 'Create Account' }));
    await screen.findByText('Setup Page');
    expect(sent).toEqual([{ email: 'a@example.com', username: 'stephen', password: 'long-enough-1', signup_code: 'ringside' }]);
    expect(localStorage.getItem('token')).toBe('access');
    expect(localStorage.getItem('refreshToken')).toBe('refresh');
  });

  it('leaves the code out when anyone may register', async () => {
    serveSignup(false);
    openRegister();
    await waitFor(() => expect(fetch).toHaveBeenCalledWith('/game/auth/signup', expect.anything()));
    expect(screen.queryByLabelText('Sign-up code')).toBeNull();
    fireEvent.click(screen.getByRole('button', { name: 'Create Account' }));
    await screen.findByText('Setup Page');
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
    const resetCodeInput = screen.getByLabelText<HTMLInputElement>('Reset code');
    const newPasswordInput = screen.getByLabelText('New password');
    expect(resetCodeInput.value).toBe('abc.def');
    expect(resetCodeInput.getAttribute('aria-label')).toBeNull();
    expect(newPasswordInput.getAttribute('aria-label')).toBeNull();
    expect(newPasswordInput.getAttribute('autocomplete')).toBe('new-password');
    expect(screen.getByText('Reset code', { selector: 'label' }).getAttribute('for')).toBe(resetCodeInput.id);
    expect(screen.getByText('New password', { selector: 'label' }).getAttribute('for')).toBe(newPasswordInput.id);
    expect(screen.queryByLabelText('Username')).toBeNull();

    const modeGroup = screen.getByRole('group', { name: 'Authentication mode' });
    expect(within(modeGroup).getByRole('button', { name: 'Login' }).getAttribute('aria-pressed')).toBe('false');
    expect(within(modeGroup).getByRole('button', { name: 'Register' }).getAttribute('aria-pressed')).toBe('false');

    fireEvent.change(newPasswordInput, { target: { value: 'long-enough-2' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save and sign in' }));
    expect((await screen.findByRole('alert')).textContent).toContain('Ask for a new one');
    fireEvent.click(screen.getByRole('button', { name: 'Save and sign in' }));
    await screen.findByText('Signed in');
    expect(sent[1]).toEqual({ code: 'abc.def', new_password: 'long-enough-2' });
    expect(localStorage.getItem('token')).toBe('access');
  });

  it('offers the reset form to somebody who forgot their password', () => {
    serveSignup(false);
    render(<MemoryRouter initialEntries={['/login']}><AuthProvider><LoginPage /></AuthProvider></MemoryRouter>);
    fireEvent.click(screen.getByRole('button', { name: 'Forgot your password?' }));
    expect(screen.getByLabelText('Reset code')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Login' }));
    expect(screen.getByLabelText('Username')).toBeTruthy();
  });
});
