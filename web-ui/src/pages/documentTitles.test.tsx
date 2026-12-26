// @vitest-environment jsdom
import type { ReactNode } from 'react';
import { cleanup, render, waitFor } from '@testing-library/react';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { MemoryRouter, Route, Routes } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import PromoterDashboard from './PromoterDashboard';
import WrestlerDashboard from './WrestlerDashboard';
import ManagerDashboard from './ManagerDashboard';
import ShowViewerPage from './ShowViewerPage';
import CardBuilderPage from './CardBuilderPage';
import ShowPage from './ShowPage';
import TitlePage from './TitlePage';
import ShowsHubPage from './ShowsHubPage';
import TournamentsPage from './TournamentsPage';
import WatchPage from './WatchPage';
import JoinPage from './JoinPage';
import FeudPage from './FeudPage';
import WrestlerPage from './WrestlerPage';
import MeetingPage from './MeetingPage';
import RecordsPage from './RecordsPage';
import PuzzlePage from './PuzzlePage';
import { TAB_LABELS, tabPath, type TabKey } from './promoterScreens';
import { api } from '../api/client';

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(r => { resolve = r; });
  return { promise, resolve };
}

const gameState = vi.hoisted(() => ({
  worldId: 'world-1' as string | null,
  playerId: 'player-1' as string | null,
  playerType: 'promoter' as string | null,
  federationId: 'fed-1' as string | null,
  wrestlerId: 'wrestler-1' as string | null,
  savedWorldId: 'world-1' as string | null,
  savedWorldIds: ['world-1'],
  setGame: vi.fn(),
  clearGame: vi.fn(),
}));

const authState = vi.hoisted(() => ({
  user: { id: 'account-1', username: 'booker' } as { id: string; username: string } | null,
  token: 'test-token' as string | null,
  sessionStatus: 'ready' as const,
  login: vi.fn(),
  register: vi.fn(),
  logout: vi.fn(),
  retrySessionCheck: vi.fn(),
}));

vi.mock('../context/GameContext', () => ({ useGame: () => gameState }));
vi.mock('../context/AuthContext', () => ({ useAuth: () => authState }));

function renderRoute(initialEntry: string, path: string, element: ReactNode) {
  const queryClient = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[initialEntry]}>
        <Routes>
          <Route path={path} element={element} />
          <Route path="/setup" element={<div>Setup</div>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

beforeEach(() => {
  document.title = 'LLMFed';
  vi.stubGlobal('WebSocket', class { close() {} });
  vi.stubGlobal('fetch', vi.fn(async () => Response.json([])));
});

afterEach(() => {
  cleanup();
  document.title = 'LLMFed';
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('page document titles', () => {
  it('sets a descriptive title for all promoter screens while loading and after federation loads', async () => {
    const tabs = Object.keys(TAB_LABELS) as TabKey[];
    const fedDeferred = deferred<Response>();

    vi.stubGlobal('fetch', vi.fn(async (path: string) => {
      if (path === '/game/federations/fed-1') return fedDeferred.promise;
      if (path === '/game/worlds/world-1') return Response.json({ current_game_date: '2026-01-02' });
      if (path.endsWith('/audience')) return Response.json({ current: null, shows: [] });
      return Response.json([]);
    }));

    const first = renderRoute('/promoter/roster', '/promoter/:screen?', <PromoterDashboard />);
    expect(document.title).toBe('Roster - Promoter - LLMFed');
    fedDeferred.resolve(Response.json({ name: 'Apex Pro Wrestling' }));
    await waitFor(() => {
      expect(document.title).toBe('Roster - Apex Pro Wrestling - LLMFed');
    });
    first.unmount();

    vi.stubGlobal('fetch', vi.fn(async (path: string) => {
      if (path === '/game/federations/fed-1') return Response.json({ name: 'Apex Pro Wrestling' });
      if (path === '/game/worlds/world-1') return Response.json({ current_game_date: '2026-01-02' });
      if (path.endsWith('/audience')) return Response.json({ current: null, shows: [] });
      if (
        path.endsWith('/business') ||
        path.endsWith('/merch') ||
        path.endsWith('/vision') ||
        path.includes('/assistant')
      ) {
        return new Response(null, { status: 404 });
      }
      return Response.json([]);
    }));

    for (const tab of tabs) {
      const view = renderRoute(tabPath(tab), '/promoter/:screen?', <PromoterDashboard />);
      await waitFor(() => {
        expect(document.title).toBe(`${TAB_LABELS[tab]} - Apex Pro Wrestling - LLMFed`);
      });
      view.unmount();
    }
  });

  it('transitions WrestlerDashboard from fallback to wrestler name', async () => {
    const wrestlerDeferred = deferred<Awaited<ReturnType<typeof api.getWrestler>>>();
    vi.spyOn(api, 'getWorld').mockResolvedValue({
      id: 'world-1',
      name: 'Main World',
      current_game_date: '2026-01-02',
    } as Awaited<ReturnType<typeof api.getWorld>>);
    vi.spyOn(api, 'getWrestler').mockImplementation(() => wrestlerDeferred.promise);
    vi.spyOn(api, 'getNarrative').mockResolvedValue([]);
    vi.spyOn(api, 'listFederations').mockResolvedValue([]);
    vi.spyOn(api, 'getWrestlerStable').mockResolvedValue(null as never);
    vi.spyOn(api, 'getWrestlerManager').mockResolvedValue(null as never);
    vi.spyOn(api, 'getWrestlerGoals').mockResolvedValue([]);

    renderRoute('/wrestler', '/wrestler', <WrestlerDashboard />);
    expect(document.title).toBe('Wrestler Dashboard - LLMFed');

    wrestlerDeferred.resolve({
      wrestler: { id: 'wrestler-1', name: 'Jake Storm', condition: 90, popularity: 75, alignment: 'face' },
      stats: {},
    } as Awaited<ReturnType<typeof api.getWrestler>>);
    await waitFor(() => {
      expect(document.title).toBe('Jake Storm - Wrestler - LLMFed');
    });
  });

  it('transitions ShowViewerPage from fallback to show name', async () => {
    const showDeferred = deferred<Awaited<ReturnType<typeof api.getShowCard>>>();
    vi.spyOn(api, 'getShowCard').mockImplementation(() => showDeferred.promise);

    renderRoute('/show/show-1', '/show/:showId', <ShowViewerPage />);
    expect(document.title).toBe('Show - LLMFed');

    showDeferred.resolve({
      show: {
        name: 'Summer Clash',
        game_date: '2026-06-01',
        venue: 'Arena',
        show_type: 'ppv',
        is_completed: true,
        is_canceled: false,
        world_id: 'world-1',
      },
      segments: [],
    } as Awaited<ReturnType<typeof api.getShowCard>>);
    await waitFor(() => {
      expect(document.title).toBe('Summer Clash - Show - LLMFed');
    });
  });

  it('transitions CardBuilderPage from fallback to show name', async () => {
    const showDeferred = deferred<Awaited<ReturnType<typeof api.getShowCard>>>();
    vi.spyOn(api, 'getShowCard').mockImplementation(() => showDeferred.promise);
    vi.spyOn(api, 'getRoster').mockResolvedValue([]);
    vi.spyOn(api, 'getChampionships').mockResolvedValue([]);

    renderRoute('/show/show-1/book', '/show/:showId/book', <CardBuilderPage />);
    expect(document.title).toBe('Card Builder - LLMFed');

    showDeferred.resolve({
      show: {
        name: 'Summer Clash',
        game_date: '2026-06-01',
        venue: 'Arena',
        is_completed: false,
        is_canceled: false,
        federation_id: 'fed-1',
        world_id: 'world-1',
      },
      segments: [],
    } as Awaited<ReturnType<typeof api.getShowCard>>);
    await waitFor(() => {
      expect(document.title).toBe('Card Builder - Summer Clash - LLMFed');
    });
  });

  it('transitions ShowPage from fallback to show name', async () => {
    const pageDeferred = deferred<Awaited<ReturnType<typeof api.getShowPage>>>();
    vi.spyOn(api, 'getShowPage').mockImplementation(() => pageDeferred.promise);

    renderRoute('/show/show-1/page', '/show/:showId/page', <ShowPage />);
    expect(document.title).toBe('Show Poster - LLMFed');

    pageDeferred.resolve({
      name: 'Summer Clash',
      status: 'completed',
      date: '2026-06-01',
      venue: 'Arena',
      federation: 'Apex Pro Wrestling',
      segments: [],
      title_changes: [],
      poster: {
        headline: 'Summer Clash',
        main_event: ['Jake Storm', 'Rex Vance'],
        undercard: [],
        date: '2026-06-01',
        venue: 'Arena',
        promotion: 'Apex',
      },
    } as unknown as Awaited<ReturnType<typeof api.getShowPage>>);
    await waitFor(() => {
      expect(document.title).toBe('Summer Clash - Show Poster - LLMFed');
    });
  });

  it('transitions TitlePage from fallback to championship name', async () => {
    const titleDeferred = deferred<Awaited<ReturnType<typeof api.getTitlePage>>>();
    vi.spyOn(api, 'getTitlePage').mockImplementation(() => titleDeferred.promise);

    renderRoute('/titles/title-1', '/titles/:championshipId', <TitlePage />);
    expect(document.title).toBe('Championship - LLMFed');

    titleDeferred.resolve({
      name: 'World Heavyweight Championship',
      federation: 'Apex Pro Wrestling',
      prestige: 90,
      is_active: true,
      current_holder: 'Jake Storm',
      reigns: [],
    } as unknown as Awaited<ReturnType<typeof api.getTitlePage>>);
    await waitFor(() => {
      expect(document.title).toBe('World Heavyweight Championship - Championship - LLMFed');
    });
  });

  it('sets titles for ShowsHubPage, TournamentsPage hub and bracket, WatchPage, JoinPage, FeudPage, WrestlerPage, and RecordsPage', async () => {
    vi.spyOn(api, 'listFederations').mockResolvedValue([]);
    vi.spyOn(api, 'getWorldShowsPage').mockResolvedValue({
      shows: [],
      counts: { all: 0, upcoming: 0, completed: 0, canceled: 0 },
    } as unknown as Awaited<ReturnType<typeof api.getWorldShowsPage>>);
    vi.spyOn(api, 'getPPVCalendar').mockResolvedValue({ events: [] } as unknown as Awaited<ReturnType<typeof api.getPPVCalendar>>);
    const showsView = renderRoute('/shows', '/shows', <ShowsHubPage />);
    expect(document.title).toBe('Shows Hub - LLMFed');
    showsView.unmount();

    vi.spyOn(api, 'listTournaments').mockResolvedValue([]);
    vi.spyOn(api, 'getRoster').mockResolvedValue([]);
    const hubView = renderRoute('/tournaments', '/tournaments/:tournamentId?', <TournamentsPage />);
    expect(document.title).toBe('Tournaments - LLMFed');
    hubView.unmount();

    const tournamentDeferred = deferred<Awaited<ReturnType<typeof api.getTournament>>>();
    vi.spyOn(api, 'getTournament').mockImplementation(() => tournamentDeferred.promise);
    const bracketView = renderRoute('/tournaments/cup-1', '/tournaments/:tournamentId?', <TournamentsPage />);
    expect(document.title).toBe('Tournaments - LLMFed');
    tournamentDeferred.resolve({
      tournament_id: 'cup-1',
      name: 'King of the Ring',
      format: 'single_elimination',
      is_complete: false,
      participant_count: 4,
      participants: [],
      bouts: [],
    } as unknown as Awaited<ReturnType<typeof api.getTournament>>);
    await waitFor(() => {
      expect(document.title).toBe('King of the Ring - Tournaments - LLMFed');
    });
    bracketView.unmount();

    const worldDeferred = deferred<Awaited<ReturnType<typeof api.getWorld>>>();
    vi.spyOn(api, 'getWorld').mockImplementation(() => worldDeferred.promise);
    vi.spyOn(api, 'getNews').mockResolvedValue([]);
    const watchView = renderRoute('/watch/world-1', '/watch/:worldId', <WatchPage />);
    expect(document.title).toBe('Watch World - LLMFed');
    worldDeferred.resolve({
      id: 'world-1',
      name: 'Main Timeline',
      current_game_date: '2026-01-02',
    } as Awaited<ReturnType<typeof api.getWorld>>);
    await waitFor(() => {
      expect(document.title).toBe('Watch Main Timeline - LLMFed');
    });
    watchView.unmount();

    const joinView = renderRoute('/join/ABC123', '/join/:code', <JoinPage />);
    expect(document.title).toBe('Join World - LLMFed');
    joinView.unmount();

    const feudDeferred = deferred<Awaited<ReturnType<typeof api.getFeudStory>>>();
    vi.spyOn(api, 'getFeudStory').mockImplementation(() => feudDeferred.promise);
    const feudView = renderRoute('/feuds/feud-1', '/feuds/:storylineId', <FeudPage />);
    expect(document.title).toBe('Feud - LLMFed');
    feudDeferred.resolve({
      name: 'Blood Feud',
      sides: [],
      status: 'active',
      heat: 85,
      packages: [],
      beats: [],
    } as unknown as Awaited<ReturnType<typeof api.getFeudStory>>);
    await waitFor(() => {
      expect(document.title).toBe('Blood Feud - Feud - LLMFed');
    });
    feudView.unmount();

    const wrestlerPageDeferred = deferred<Awaited<ReturnType<typeof api.getWrestlerPage>>>();
    vi.spyOn(api, 'getWrestlerPage').mockImplementation(() => wrestlerPageDeferred.promise);
    vi.spyOn(api, 'getMoveset').mockResolvedValue({
      wrestler_id: 'w-1',
      moves: [],
      can_change: false,
      options: [],
    } as unknown as Awaited<ReturnType<typeof api.getMoveset>>);
    const wrestlerView = renderRoute('/wrestlers/w-1', '/wrestlers/:wrestlerId', <WrestlerPage />);
    expect(document.title).toBe('Wrestler - LLMFed');
    wrestlerPageDeferred.resolve({
      name: 'Jake Storm',
      alignment: 'face',
      popularity: 80,
      record: { matches: 0, wins: 0, losses: 0, draws: 0, longest_win_streak: 0, current_streak: { kind: null, count: 0 } },
      titles: [],
      best_matches: [],
      rivals: [],
      allies: [],
      storylines: [],
    } as unknown as Awaited<ReturnType<typeof api.getWrestlerPage>>);
    await waitFor(() => {
      expect(document.title).toBe('Jake Storm - Wrestler - LLMFed');
    });
    wrestlerView.unmount();

    vi.spyOn(api, 'getRecordBook').mockResolvedValue({
      longest_reigns: [],
      best_matches: [],
      win_streaks: [],
    } as unknown as Awaited<ReturnType<typeof api.getRecordBook>>);
    const recordsView = renderRoute('/records', '/records', <RecordsPage />);
    expect(document.title).toBe('Record Book - LLMFed');
    recordsView.unmount();

    const meetingDeferred = deferred<Awaited<ReturnType<typeof api.getMeeting>>>();
    vi.spyOn(api, 'getMeeting').mockImplementation(() => meetingDeferred.promise);
    vi.spyOn(api, 'getTurn').mockResolvedValue({ shared: false, can_advance: true } as unknown as Awaited<ReturnType<typeof api.getTurn>>);
    const meetingView = renderRoute('/meeting', '/meeting', <MeetingPage />);
    expect(document.title).toBe('Monday Meeting - LLMFed');
    meetingDeferred.resolve({
      federation: 'Apex Pro Wrestling',
      week_of: '2026-01-05',
      steps: [],
    } as unknown as Awaited<ReturnType<typeof api.getMeeting>>);
    await waitFor(() => {
      expect(document.title).toBe('Monday Meeting - Apex Pro Wrestling - LLMFed');
    });
    meetingView.unmount();

    vi.spyOn(api, 'getPuzzle').mockResolvedValue({
      day: '2026-01-05',
      matches: 5,
      streak: 1,
      left: 3,
      rules: [],
      roster: [],
      goes: [],
    } as unknown as Awaited<ReturnType<typeof api.getPuzzle>>);
    const puzzleView = renderRoute('/puzzle', '/puzzle', <PuzzlePage />);
    expect(document.title).toBe('Booking Puzzle - LLMFed');
    puzzleView.unmount();

    const prevPlayerType = gameState.playerType;
    gameState.playerType = 'manager';
    try {
      const managerDeferred = deferred<Awaited<ReturnType<typeof api.getMyManager>>>();
      vi.spyOn(api, 'getWorld').mockResolvedValue({
        id: 'world-1',
        name: 'Main World',
        current_game_date: '2026-01-02',
      } as Awaited<ReturnType<typeof api.getWorld>>);
      vi.spyOn(api, 'getMyManager').mockImplementation(() => managerDeferred.promise);
      vi.spyOn(api, 'getProspects').mockResolvedValue([]);
      const managerView = renderRoute('/manager', '/manager', <ManagerDashboard />);
      expect(document.title).toBe('Manager Dashboard - LLMFed');
      managerDeferred.resolve({
        manager: { id: 'mgr-1', name: 'Bobby Heenan', mic_skill: 95, charisma: 90, cunning: 90, interference_skill: 80 },
        money: 10000,
        earned: 5000,
        standing: 80,
        room: 3,
        clients: [],
        waiting: [],
        cut: { min: 5, max: 30, fair: 15 },
        lesson: { skills: [], wait: 0, cost: 500 },
        log: [],
      } as unknown as Awaited<ReturnType<typeof api.getMyManager>>);
      await waitFor(() => {
        expect(document.title).toBe('Bobby Heenan - Manager - LLMFed');
      });
      managerView.unmount();
    } finally {
      gameState.playerType = prevPlayerType;
    }
  });
});
