// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { AuthProvider, useAuth } from '../context/AuthContext';
import SchedulerControls from './SchedulerControls';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function SignedInScheduler() {
  const { user } = useAuth();
  return user ? <SchedulerControls /> : null;
}

it.each([
  { role: 'player', running: false },
  { role: 'player', running: true },
  { role: 'admin', running: false },
  { role: 'admin', running: true },
])('shows the appropriate controls for $role when running is $running', async ({ role, running }) => {
  localStorage.setItem('token', 'scheduler-test-token');
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/auth/me') return Response.json({ id: 'scheduler-user', role });
    if (path === '/scheduler/status') return Response.json({ running });
    return new Response(null, { status: 404 });
  }));

  render(<AuthProvider><SignedInScheduler /></AuthProvider>);

  expect(await screen.findByText(running ? 'Running' : 'Stopped')).toBeDefined();
  expect((screen.getByRole<HTMLButtonElement>('button', { name: 'Refresh' })).disabled).toBe(false);

  const start = screen.queryByRole('button', { name: 'Start Auto-Tick' });
  const stop = screen.queryByRole('button', { name: 'Stop Auto-Tick' });
  const interval = screen.queryByRole('spinbutton');
  if (role === 'admin') {
    expect(interval).not.toBeNull();
    if (running) {
      expect(start).toBeNull();
      expect(stop).not.toBeNull();
    } else {
      expect(start).not.toBeNull();
      expect(stop).toBeNull();
    }
  } else {
    expect(interval).toBeNull();
    expect(start).toBeNull();
    expect(stop).toBeNull();
  }
});
