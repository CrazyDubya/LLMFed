// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { AuthProvider } from './AuthContext';
import { GameProvider } from './GameContext';
import { RealtimeProvider } from './RealtimeContext';
import NotificationBell from '../components/NotificationBell';
import LiveShowPanel from '../components/LiveShowPanel';
import MultiplayerPanel from '../components/MultiplayerPanel';
import WatchPage from '../pages/WatchPage';

class MockWebSocket {
  static instances: MockWebSocket[] = [];
  static OPEN = 1;
  static CLOSED = 3;

  url: string;
  protocols?: string | string[];
  readyState = MockWebSocket.OPEN;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  sent: string[] = [];

  constructor(url: string, protocols?: string | string[]) {
    this.url = url;
    this.protocols = protocols;
    MockWebSocket.instances.push(this);
  }

  send(data: string) {
    this.sent.push(data);
  }

  close() {
    this.readyState = MockWebSocket.CLOSED;
    this.onclose?.();
  }

  emit(payload: object) {
    this.onmessage?.({ data: JSON.stringify(payload) });
  }
}

function renderWithProviders(ui: React.ReactElement, initialRoute = '/promoter') {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialRoute]}>
        <AuthProvider>
          <GameProvider>
            <RealtimeProvider>{ui}</RealtimeProvider>
          </GameProvider>
        </AuthProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

afterEach(() => {
  cleanup();
  localStorage.clear();
  MockWebSocket.instances = [];
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('RealtimeProvider delta cache and /ws/user alert stream', () => {
  it('streams alerts over /ws/user into NotificationBell with zero 60s polling or extra GETs', async () => {
    let notificationGets = 0;
    vi.stubGlobal('fetch', vi.fn(async (path: string) => {
      if (path === '/game/auth/me') return Response.json({ id: 'u1', username: 'booker' });
      if (path.startsWith('/game/notifications')) {
        notificationGets += 1;
        return Response.json({ unread: 0, items: [] });
      }
      return Response.json({});
    }));
    vi.stubGlobal('WebSocket', MockWebSocket);
    localStorage.setItem('token', 'tok-1');

    renderWithProviders(<NotificationBell />);

    await waitFor(() => {
      expect(MockWebSocket.instances.some((ws) => ws.url.endsWith('/ws/user'))).toBe(true);
    });
    expect(notificationGets).toBe(1);

    const userSocket = MockWebSocket.instances.find((ws) => ws.url.endsWith('/ws/user'))!;
    act(() => userSocket.onopen?.());

    // Push a live notification frame over /ws/user — should patch inbox without any GET.
    act(() => {
      userSocket.emit({
        type: 'notification',
        seq: 1,
        item: {
          id: 'n-live-1',
          kind: 'show_live',
          title: 'Apex Clash is live',
          body: 'Opening bell just rang.',
          link: '/promoter?tab=live',
          read: false,
          created_at: new Date().toISOString(),
        },
      });
    });

    expect(await screen.findByText('1')).toBeDefined();
    expect(notificationGets).toBe(1);

    fireEvent.click(screen.getByRole('button', { name: /Alerts/i }));
    expect(screen.getByText('Apex Clash is live')).toBeDefined();

    // Another tab marking read over /ws/user clears the unread badge without a GET.
    act(() => {
      userSocket.emit({ type: 'notifications_read', seq: 2, ids: ['n-live-1'] });
    });
    await waitFor(() => expect(screen.queryByText('1')).toBeNull());
    expect(notificationGets).toBe(1);

    // Advancing 2 minutes should NOT trigger any legacy 60s polling GET.
    vi.useFakeTimers();
    act(() => vi.advanceTimersByTime(120_000));
    expect(notificationGets).toBe(1);
  });

  it('patches LiveShowPanel on live deltas with +N live indicator and zero extra show GETs', async () => {
    let showGets = 0;
    const baseShow = {
      show_id: 'show-1',
      name: 'Friday Fight Night',
      game_date: '2026-04-01',
      status: 'live' as const,
      crowd: 75,
      overall_rating: null,
      attendance: null,
      you_run_it: false,
      run_in_fee: 1000,
      change_finish_morale: -5,
      reactions: ['cheer', 'boo', 'fire', 'sleep'] as const,
      segments: [
        {
          segment_id: 'seg-1',
          position: 1,
          type: 'match',
          title: 'Atlas vs Blaze',
          status: 'done' as const,
          rating: 4.5,
          crowd: 'hot',
          audible: null,
          winner: 'Atlas',
          reactions: { cheer: 1 },
          your_reaction: null,
        },
        {
          segment_id: 'seg-2',
          position: 2,
          type: 'match',
          title: 'Crane vs Drake',
          status: 'next' as const,
          rating: null,
          crowd: null,
          audible: null,
          reactions: {},
          your_reaction: null,
        },
      ],
      bench: [],
    };

    vi.stubGlobal('fetch', vi.fn(async (path: string) => {
      if (path === '/game/auth/me') return Response.json({ id: 'u2', username: 'watcher' });
      if (path === '/game/worlds/w1/live') {
        return Response.json({
          shows: [{ show_id: 'show-1', name: 'Friday Fight Night', game_date: '2026-04-01', status: 'live', yours: false }],
        });
      }
      if (path === '/game/worlds/w1/live/show-1') {
        showGets += 1;
        return Response.json(baseShow);
      }
      return Response.json({});
    }));
    vi.stubGlobal('WebSocket', MockWebSocket);
    localStorage.setItem('token', 'tok-2');

    renderWithProviders(<LiveShowPanel worldId="w1" />);

    const showButton = await screen.findByRole('button', { name: /Friday Fight Night/ });
    fireEvent.click(showButton);
    expect(await screen.findByText('Atlas vs Blaze')).toBeDefined();
    expect(showGets).toBe(1);

    await waitFor(() => {
      expect(MockWebSocket.instances.some((ws) => ws.url.endsWith('/ws/w1'))).toBe(true);
    });
    const worldSocket = MockWebSocket.instances.find((ws) => ws.url.endsWith('/ws/w1'))!;
    act(() => worldSocket.onopen?.());

    // Live reaction delta patches tally + shows "+1 live" without refetching /live/show-1.
    act(() => {
      worldSocket.emit({
        type: 'live_reaction_tally',
        seq: 1,
        world_id: 'w1',
        show_id: 'show-1',
        show_name: 'Friday Fight Night',
        segment_id: 'seg-1',
        segment_title: 'Atlas vs Blaze',
        reaction: 'fire',
        reactions: { cheer: 1, fire: 2 },
        your_reaction: 'fire',
        watchers: 4,
      });
    });

    expect(await screen.findByText('+1 live')).toBeDefined();
    expect(screen.getByText(/4 watching/)).toBeDefined();
    expect(showGets).toBe(1);

    // Live segment done delta patches segment 2 in place without refetching /live/show-1.
    act(() => {
      worldSocket.emit({
        type: 'live_segment_done',
        seq: 2,
        world_id: 'w1',
        show_id: 'show-1',
        watchers: 4,
        show: {
          ...baseShow,
          segments: [
            baseShow.segments[0],
            {
              ...baseShow.segments[1],
              status: 'done',
              rating: 4.8,
              winner: 'Crane',
            },
          ],
        },
      });
    });

    expect(await screen.findByText('4.8★')).toBeDefined();
    expect(showGets).toBe(1);
  });

  it('patches MultiplayerPanel on turn_state_delta without refetching GET /turn, and syncs once on sequence gap', async () => {
    let turnGets = 0;
    const initialTurn = {
      world_id: 'w-turn',
      shared: true,
      tick_mode: 'ready' as const,
      current_tick: 1,
      current_game_date: '2026-04-01',
      is_host: true,
      can_advance: false,
      you_are_ready: false,
      league_clock: null,
      players: [
        { name: 'Apex', player_type: 'promoter', is_host: true, ready: false, days: null, is_you: true },
        { name: 'Summit', player_type: 'promoter', is_host: false, ready: false, days: null, is_you: false },
      ],
    };

    vi.stubGlobal('fetch', vi.fn(async (path: string) => {
      if (path === '/game/auth/me') return Response.json({ id: 'u3', username: 'host' });
      if (path === '/game/worlds/w-turn/turn') {
        turnGets += 1;
        return Response.json(initialTurn);
      }
      if (path === '/game/worlds/w-turn/invites') return Response.json([]);
      return Response.json({});
    }));
    vi.stubGlobal('WebSocket', MockWebSocket);
    localStorage.setItem('token', 'tok-3');

    renderWithProviders(<MultiplayerPanel worldId="w-turn" />);

    expect(await screen.findByText(/Waiting on .*Summit/)).toBeDefined();
    expect(turnGets).toBe(1);

    await waitFor(() => {
      expect(MockWebSocket.instances.some((ws) => ws.url.endsWith('/ws/w-turn'))).toBe(true);
    });
    const worldSocket = MockWebSocket.instances.find((ws) => ws.url.endsWith('/ws/w-turn'))!;
    act(() => worldSocket.onopen?.());

    // Contiguous seq=1 turn_state_delta patches in place with ZERO extra GET /turn.
    act(() => {
      worldSocket.emit({
        type: 'turn_state_delta',
        seq: 1,
        world_id: 'w-turn',
        summary: '1/2 ready',
        turn: {
          ...initialTurn,
          players: [
            initialTurn.players[0],
            { ...initialTurn.players[1], ready: true },
          ],
        },
      });
    });

    await waitFor(() => {
      expect(screen.queryByText(/Waiting on .*Summit/)).toBeNull();
    });
    expect(turnGets).toBe(1);

    // Sequence gap (seq 1 -> seq 4) triggers exactly one snapshot resync GET /turn.
    act(() => {
      worldSocket.emit({
        type: 'turn_state_delta',
        seq: 4,
        world_id: 'w-turn',
        summary: '2/2 ready',
        turn: {
          ...initialTurn,
          can_advance: true,
          you_are_ready: true,
          players: initialTurn.players.map((p) => ({ ...p, ready: true })),
        },
      });
    });

    await waitFor(() => expect(turnGets).toBe(2));
  });

  it('connects WatchPage to /ws/{worldId}, renders LiveActivityStrip and NotificationBell, and patches world date on tick', async () => {
    vi.stubGlobal('fetch', vi.fn(async (path: string) => {
      if (path === '/game/auth/me') return Response.json({ id: 'u4', username: 'spectator' });
      if (path.startsWith('/game/notifications')) return Response.json({ unread: 0, items: [] });
      if (path === '/game/worlds/w-watch') {
        return Response.json({ id: 'w-watch', name: 'Global Fed', current_game_date: '2026-05-01', current_tick: 10 });
      }
      if (path === '/game/worlds/w-watch/federations') return Response.json([]);
      if (path.startsWith('/game/worlds/w-watch/narrative')) return Response.json([]);
      if (path.startsWith('/worlds/w-watch/shows')) {
        return Response.json({ shows: [], counts: { all: 0, completed: 0, upcoming: 0 } });
      }
      return Response.json({});
    }));
    vi.stubGlobal('WebSocket', MockWebSocket);
    localStorage.setItem('token', 'tok-4');

    renderWithProviders(
      <Routes>
        <Route path="/watch/:worldId" element={<WatchPage />} />
      </Routes>,
      '/watch/w-watch',
    );

    expect(await screen.findByRole('heading', { name: 'Global Fed' })).toBeDefined();
    expect(screen.getByText(/2026-05-01/)).toBeDefined();
    expect(screen.getByRole('button', { name: /Alerts/i })).toBeDefined();
    expect(screen.getByTestId('live-activity-strip')).toBeDefined();

    await waitFor(() => {
      expect(MockWebSocket.instances.some((ws) => ws.url.endsWith('/ws/w-watch'))).toBe(true);
    });
    const worldSocket = MockWebSocket.instances.find((ws) => ws.url.endsWith('/ws/w-watch'))!;
    act(() => worldSocket.onopen?.());

    // Tick event patches current_game_date in place on WatchPage.
    act(() => {
      worldSocket.emit({
        type: 'tick',
        seq: 1,
        world_id: 'w-watch',
        game_date: '2026-05-02',
        tick: 11,
      });
    });

    expect(await screen.findByText(/2026-05-02/)).toBeDefined();
  });
});
