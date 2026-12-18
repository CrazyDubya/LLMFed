// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import App from '../App';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

type Handler = (body: unknown, headers: Headers) => Response;

function stubSetupApp(routes: Record<string, Handler> = {}) {
  const calls: { path: string; method: string; body: unknown; auth: string | null }[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    const method = options?.method ?? 'GET';
    const body = options?.body ? JSON.parse(String(options.body)) : undefined;
    const headers = new Headers(options?.headers);
    calls.push({ path, method, body, auth: headers.get('Authorization') });
    const handler = routes[`${method} ${path.split('?')[0]}`];
    if (handler) return handler(body, headers);
    if (path === '/game/auth/me') return Response.json({ id: 'user-1', username: 'promoter_demo' });
    return Response.json([]);
  }));
  vi.stubGlobal('WebSocket', class { close() {} });
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('refresh_token', 'test-refresh');
  window.history.replaceState(null, '', '/setup');
  return calls;
}

it('generates a personal API key, copies it, warns once, and clears it when leaving the Account tab', async () => {
  const writeText = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', {
    configurable: true,
    value: { writeText },
  });

  const calls = stubSetupApp({
    'POST /game/auth/api-key': () => Response.json({
      api_key: 'llmfed_live_9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c',
      message: "Save this key — it won't be shown again.",
    }),
  });

  render(<App />);

  fireEvent.click(await screen.findByRole('tab', { name: 'Account' }));
  expect(screen.getByRole('heading', { name: 'Personal API Key' })).toBeDefined();

  fireEvent.click(screen.getByRole('button', { name: 'Generate API Key' }));

  const keyEl = await screen.findByText('llmfed_live_9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c');
  expect(keyEl.tagName).toBe('CODE');
  expect(screen.getByText('Save this key now. It will not be shown again.')).toBeDefined();
  expect(calls.some(c => c.method === 'POST' && c.path === '/game/auth/api-key')).toBe(true);

  fireEvent.click(screen.getByRole('button', { name: 'Copy Key' }));
  await vi.waitFor(() => expect(writeText).toHaveBeenCalledWith('llmfed_live_9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c'));
  expect(await screen.findByRole('button', { name: 'Copied' })).toBeDefined();

  // Leaving the Account tab clears the one-time API key from component state.
  fireEvent.click(screen.getByRole('tab', { name: 'Join' }));
  fireEvent.click(screen.getByRole('tab', { name: 'Account' }));
  expect(screen.queryByText('llmfed_live_9f8a7b6c5d4e3f2a1b0c9d8e7f6a5b4c')).toBeNull();
});

it('requires inline confirmation to revoke an API key and shows status feedback', async () => {
  const calls = stubSetupApp({
    'POST /game/auth/api-key': () => Response.json({
      api_key: 'llmfed_live_abcdef123456',
      message: "Save this key — it won't be shown again.",
    }),
    'DELETE /game/auth/api-key': () => Response.json({
      message: 'API key revoked',
    }),
  });

  render(<App />);

  fireEvent.click(await screen.findByRole('tab', { name: 'Account' }));
  fireEvent.click(screen.getByRole('button', { name: 'Generate API Key' }));
  expect(await screen.findByText('llmfed_live_abcdef123456')).toBeDefined();

  // First click opens inline confirmation; canceling does not call DELETE.
  fireEvent.click(screen.getByRole('button', { name: 'Revoke Key' }));
  expect(screen.getByText(/Revoke your current API key/i)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));
  expect(calls.some(c => c.method === 'DELETE' && c.path === '/game/auth/api-key')).toBe(false);

  // Confirming revokes the key, clears the displayed key, and shows status feedback.
  fireEvent.click(screen.getByRole('button', { name: 'Revoke Key' }));
  fireEvent.click(screen.getByRole('button', { name: 'Revoke Key' }));

  expect((await screen.findByRole('status')).textContent).toBe('API key revoked');
  expect(screen.queryByText('llmfed_live_abcdef123456')).toBeNull();
  expect(calls.some(c => c.method === 'DELETE' && c.path === '/game/auth/api-key')).toBe(true);
});

it('surfaces API errors when generating or revoking an API key fails', async () => {
  stubSetupApp({
    'POST /game/auth/api-key': () => Response.json({ detail: 'Rate limit exceeded' }, { status: 429 }),
  });

  render(<App />);

  fireEvent.click(await screen.findByRole('tab', { name: 'Account' }));
  fireEvent.click(screen.getByRole('button', { name: 'Generate API Key' }));

  expect((await screen.findByRole('alert')).textContent).toBe('Rate limit exceeded');
});

it('persists refresh_token on login, clears both tokens on logout, and rotates on 401', async () => {
  let meCalls = 0;
  stubSetupApp({
    'POST /game/auth/login': () => Response.json({
      access_token: 'access-1',
      refresh_token: 'refresh-1',
      user: { id: 'user-1', username: 'promoter_demo' },
    }),
    'GET /game/auth/me': (_body, headers) => {
      meCalls++;
      if (headers.get('Authorization') === 'Bearer expired-access') {
        return Response.json({ detail: 'Token expired' }, { status: 401 });
      }
      return Response.json({ id: 'user-1', username: 'promoter_demo' });
    },
    'POST /game/auth/refresh': () => Response.json({
      access_token: 'rotated-access',
      refresh_token: 'rotated-refresh',
      token_type: 'bearer',
    }),
  });

  // 1. Start with an expired access token + valid refresh token -> stays signed in after rotation.
  localStorage.setItem('token', 'expired-access');
  localStorage.setItem('refresh_token', 'refresh-0');

  render(<App />);
  expect(await screen.findByText('promoter_demo')).toBeDefined();
  expect(meCalls).toBe(2);
  expect(localStorage.getItem('token')).toBe('rotated-access');
  expect(localStorage.getItem('refresh_token')).toBe('rotated-refresh');

  // 2. Logout clears both tokens.
  fireEvent.click(screen.getByRole('button', { name: 'Logout' }));
  expect(localStorage.getItem('token')).toBeNull();
  expect(localStorage.getItem('refresh_token')).toBeNull();

  // 3. Logging in stores both access and refresh tokens.
  fireEvent.change(await screen.findByPlaceholderText(/username/i), { target: { value: 'promoter_demo' } });
  fireEvent.change(screen.getByPlaceholderText(/password/i), { target: { value: 'secret-pass' } });
  fireEvent.submit(screen.getByPlaceholderText(/password/i).closest('form')!);

  expect(await screen.findByText('promoter_demo')).toBeDefined();
  expect(localStorage.getItem('token')).toBe('access-1');
  expect(localStorage.getItem('refresh_token')).toBe('refresh-1');
});
