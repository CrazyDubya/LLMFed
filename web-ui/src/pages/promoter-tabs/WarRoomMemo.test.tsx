// @vitest-environment jsdom
import { Profiler } from 'react';
import { act, cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router';
import type { AdvanceJob } from '../../api/client';

const counters = vi.hoisted(() => ({
  promoterRenders: 0,
  warRoomRenders: 0,
  advanceControlCommits: 0,
}));

vi.mock('../../hooks/useWorldSocket', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../hooks/useWorldSocket')>();
  return {
    ...actual,
    useWorldSocket: (...args: Parameters<typeof actual.useWorldSocket>) => {
      counters.promoterRenders++;
      return actual.useWorldSocket(...args);
    },
  };
});

vi.mock('./WarRoomTab', async (importOriginal) => {
  const actual = await importOriginal<typeof import('./WarRoomTab')>();
  const RealWarRoomTab = actual.default;
  const { memo } = await import('react');
  const TrackedWarRoomTab = memo(function TrackedWarRoomTab(
    props: Parameters<typeof RealWarRoomTab>[0],
  ) {
    counters.warRoomRenders++;
    return <RealWarRoomTab {...props} />;
  });
  return { ...actual, default: TrackedWarRoomTab };
});

vi.mock('../../components/AdvanceJobControl', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../../components/AdvanceJobControl')>();
  const RealAdvanceJobControl = actual.default;
  function ProfiledAdvanceJobControl(props: Parameters<typeof RealAdvanceJobControl>[0]) {
    return (
      <Profiler
        id="AdvanceJobControl"
        onRender={() => {
          counters.advanceControlCommits++;
        }}
      >
        <RealAdvanceJobControl {...props} />
      </Profiler>
    );
  }
  return { ...actual, default: ProfiledAdvanceJobControl };
});

import { AuthProvider } from '../../context/AuthContext';
import { GameProvider } from '../../context/GameContext';
import PromoterDashboard from '../PromoterDashboard';

class MockWebSocket {
  static OPEN = 1;
  static instances: MockWebSocket[] = [];
  readyState = 0;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  send = vi.fn();
  close = vi.fn(() => { this.readyState = 3; });

  constructor() {
    MockWebSocket.instances.push(this);
  }

  open() {
    this.readyState = MockWebSocket.OPEN;
    this.onopen?.();
  }

  emit(payload: unknown) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }
}

const makeAdvanceJob = (daysDone: number, status: AdvanceJob['status'] = 'running'): AdvanceJob => ({
  id: 'adv-job-1',
  world_id: 'perf-world',
  started_by: 'perf-user',
  status,
  days_total: 30,
  days_done: daysDone,
  until: 'next_ppv',
  ppv_name: 'WrestleFest',
  start_date: '2026-01-01',
  target_date: '2026-01-31',
  game_date: `2026-01-${String(Math.min(daysDone + 1, 31)).padStart(2, '0')}`,
  stop_requested: false,
  error: null,
  started_at: '2026-01-01T00:00:00Z',
  finished_at: status === 'running' ? null : '2026-01-01T00:01:00Z',
});

beforeEach(() => {
  counters.promoterRenders = 0;
  counters.warRoomRenders = 0;
  counters.advanceControlCommits = 0;
  MockWebSocket.instances = [];
  localStorage.clear();
  vi.stubGlobal('WebSocket', MockWebSocket);
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe('PromoterDashboard and WarRoomTab WebSocket render isolation', () => {
  it('triggers 0 PromoterDashboard and 0 WarRoomTab re-renders across 60 WebSocket frames while updating AdvanceJobControl', async () => {
    let blockRefreshes = false;
    vi.stubGlobal('fetch', vi.fn(async (path: string) => {
      if (blockRefreshes) {
        return new Promise<Response>(() => {});
      }
      const responses: Record<string, unknown> = {
        '/game/auth/me': { id: 'perf-user', username: 'promoter' },
        '/game/federations/perf-fed': { id: 'perf-fed', name: 'Summit Wrestling', budget: 50000, prestige: 75 },
        '/game/federations/perf-fed/roster': [
          { id: 'w-1', name: 'Atlas Stone', popularity: 80, alignment: 'face', condition: 92, is_injured: false, is_npc: false },
          { id: 'w-2', name: 'Viper Vance', popularity: 72, alignment: 'heel', condition: 45, is_injured: true, is_npc: false },
        ],
        '/game/worlds/perf-world': { id: 'perf-world', current_game_date: '2026-01-01', current_tick: 1 },
        '/game/worlds/perf-world/advance': null,
      };
      if (path in responses) return Response.json(responses[path]);
      if (path.endsWith('/audience')) return Response.json({ current: null, shows: [] });
      if (path.includes('/storylines')) {
        return Response.json([
          { id: 'sl-1', name: 'Title Feud', status: 'active', storyline_type: 'feud', heat: 82 },
          { id: 'sl-2', name: 'Old Grudge', status: 'resolved', storyline_type: 'feud', heat: 40 },
        ]);
      }
      if (path.includes('/stables')) {
        return Response.json([
          {
            id: 'st-1',
            name: 'Iron Syndicate',
            alignment: 'heel',
            cohesion: 35,
            heat: 70,
            members: [
              { wrestler_id: 'w-2', wrestler_name: 'Viper Vance', role: 'enforcer', loyalty: 25 },
            ],
          },
        ]);
      }
      return Response.json([]);
    }));

    Object.entries({
      token: 'test-token',
      worldId: 'perf-world',
      federationId: 'perf-fed',
      playerType: 'promoter',
    }).forEach(([key, value]) => localStorage.setItem(key, value));

    const queryClient = new QueryClient({
      defaultOptions: { queries: { retry: false } },
    });

    render(
      <QueryClientProvider client={queryClient}>
        <MemoryRouter initialEntries={['/promoter']}>
          <AuthProvider>
            <GameProvider>
              <Routes>
                <Route path="/promoter/:screen?" element={<PromoterDashboard />} />
              </Routes>
            </GameProvider>
          </AuthProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    );

    // Wait for initial data load and WarRoomTab content
    await screen.findByRole('heading', { name: 'Summit Wrestling' });
    await screen.findByText('Unaffiliated Talent');
    expect(screen.getByText('Atlas Stone')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Viper Vance' }).parentElement?.textContent).toContain('Viper Vance: loyalty 25');

    // Open WebSocket and settle initial state
    expect(MockWebSocket.instances).toHaveLength(1);
    const ws = MockWebSocket.instances[0];
    act(() => {
      ws.open();
    });
    expect(screen.getByText('LIVE')).toBeTruthy();

    // Pause follow-up HTTP polling so we isolate WebSocket frame rendering work
    blockRefreshes = true;

    const baselinePromoterRenders = counters.promoterRenders;
    const baselineWarRoomRenders = counters.warRoomRenders;
    const baselineAdvanceCommits = counters.advanceControlCommits;

    // Simulate a 30-day advance: 30 tick frames + 30 advance progress frames (60 total)
    for (let day = 1; day <= 30; day++) {
      act(() => {
        ws.emit({ type: 'tick', world_id: 'perf-world', tick: day + 1, game_date: `2026-01-${String(day + 1).padStart(2, '0')}` });
        ws.emit({
          type: 'advance',
          world_id: 'perf-world',
          job: makeAdvanceJob(day, day === 30 ? 'done' : 'running'),
        });
      });
    }

    // Root dashboard and WarRoomTab must NOT re-render on WebSocket frames
    expect(counters.promoterRenders - baselinePromoterRenders).toBe(0);
    expect(counters.warRoomRenders - baselineWarRoomRenders).toBe(0);

    // AdvanceJobControl updated accurately through all 30 advance frames
    expect(counters.advanceControlCommits - baselineAdvanceCommits).toBeGreaterThanOrEqual(30);
    expect(screen.getByText('WrestleFest is tomorrow. Its card is open to book.')).toBeTruthy();
  });
});
