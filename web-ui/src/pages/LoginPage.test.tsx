// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from '../context/AuthContext';
import LoginPage from './LoginPage';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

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
    vi.stubGlobal('fetch', vi.fn(async () =>
      Response.json({ message: 'Invalid credentials' }, { status: 401 }),
    ));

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
    const fetchMock = vi.fn(async () =>
      Response.json({ access_token: 'tok-2', user: { id: 'u-2', username: 'rookie' } }),
    );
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
});
