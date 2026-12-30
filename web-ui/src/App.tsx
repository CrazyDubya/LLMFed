import { lazy } from 'react';
import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuthProvider, useAuth } from './context/AuthContext';
import { GameProvider, useGame } from './context/GameContext';
import { RealtimeProvider } from './context/RealtimeContext';
import HotSeatGate from './components/HotSeatGate';
import { Boundary } from './components/ui';
import LoginPage from './pages/LoginPage';
import { useDocumentTitle } from './hooks/useDocumentTitle';

// Each screen's code is fetched the first time it's opened.
const GameSetupPage = lazy(() => import('./pages/GameSetupPage'));
const PromoterDashboard = lazy(() => import('./pages/PromoterDashboard'));
const WrestlerDashboard = lazy(() => import('./pages/WrestlerDashboard'));
const ManagerDashboard = lazy(() => import('./pages/ManagerDashboard'));
const ShowViewerPage = lazy(() => import('./pages/ShowViewerPage'));
const CardBuilderPage = lazy(() => import('./pages/CardBuilderPage'));
const ShowsHubPage = lazy(() => import('./pages/ShowsHubPage'));
const TournamentsPage = lazy(() => import('./pages/TournamentsPage'));
const WatchPage = lazy(() => import('./pages/WatchPage'));
const JoinPage = lazy(() => import('./pages/JoinPage'));
const ShowPage = lazy(() => import('./pages/ShowPage'));
const TitlePage = lazy(() => import('./pages/TitlePage'));
const FeudPage = lazy(() => import('./pages/FeudPage'));
const WrestlerPage = lazy(() => import('./pages/WrestlerPage'));
const MeetingPage = lazy(() => import('./pages/MeetingPage'));
const RecordsPage = lazy(() => import('./pages/RecordsPage'));

const PuzzlePage = lazy(() => import('./pages/PuzzlePage'));

const queryClient = new QueryClient();

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const location = useLocation();
  // Come back here after signing in, so an invite link still works for someone signed out.
  if (!user) return <Navigate to="/login" state={{ from: location.pathname + location.search }} />;
  return <>{children}</>;
}

/** A signed-in screen. If it breaks, say so instead of leaving a blank page. */
function Screen({ children }: { children: React.ReactNode }) {
  const { pathname } = useLocation();
  return <Boundary key={pathname.split('/')[1]} name="this screen" screen><ProtectedRoute>{children}</ProtectedRoute></Boundary>;
}

function GameRoute() {
  const { playerType } = useGame();
  if (playerType === 'promoter') return <PromoterDashboard />;
  if (playerType === 'wrestler') return <WrestlerDashboard />;
  if (playerType === 'manager') return <ManagerDashboard />;
  return <Navigate to="/setup" />;
}

function SessionCheckingView() {
  useDocumentTitle('Checking session');
  return <div role="status" className="min-h-screen bg-surface flex items-center justify-center text-gray-400">Checking your session…</div>;
}

function SessionUnavailableView({ onRetry, onLogout }: { onRetry: () => void; onLogout: () => void }) {
  useDocumentTitle('Session unavailable');
  return (
    <main className="min-h-screen bg-surface flex items-center justify-center p-4">
      <div className="w-full max-w-md rounded-lg border border-gray-800 bg-panel p-6 text-center">
        <h1 className="text-xl font-semibold text-white">Could not check your session</h1>
        <p role="alert" className="mt-2 text-gray-400">Your sign-in is saved. Try again to continue.</p>
        <div className="mt-5 flex flex-wrap justify-center gap-3">
          <button
            type="button"
            onClick={onRetry}
            className="rounded bg-amber-600 px-4 py-2 font-semibold text-white hover:bg-amber-500"
          >
            Try again
          </button>
          <button
            type="button"
            onClick={onLogout}
            className="rounded border border-gray-700 px-4 py-2 font-semibold text-gray-300 hover:bg-gray-800"
          >
            Sign out
          </button>
        </div>
      </div>
    </main>
  );
}

function AppRoutes() {
  const { sessionStatus, retrySessionCheck, logout } = useAuth();
  if (sessionStatus === 'checking') {
    return <SessionCheckingView />;
  }
  if (sessionStatus === 'unavailable') {
    return <SessionUnavailableView onRetry={retrySessionCheck} onLogout={logout} />;
  }

  return (
    <Routes>
      <Route path="/login" element={<Boundary name="this screen" screen><LoginPage /></Boundary>} />
      <Route path="/setup" element={<Screen><GameSetupPage /></Screen>} />
      <Route path="/promoter/:screen?" element={<Screen><PromoterDashboard /></Screen>} />
      <Route path="/wrestler" element={<Screen><WrestlerDashboard /></Screen>} />
      <Route path="/manager" element={<Screen><ManagerDashboard /></Screen>} />
      <Route path="/play" element={<Screen><GameRoute /></Screen>} />
      <Route path="/show/:showId" element={<Screen><ShowViewerPage /></Screen>} />
      <Route path="/show/:showId/book" element={<Screen><CardBuilderPage /></Screen>} />
      <Route path="/show/:showId/page" element={<Screen><ShowPage /></Screen>} />
      <Route path="/titles/:championshipId" element={<Screen><TitlePage /></Screen>} />
      <Route path="/feuds/:storylineId" element={<Screen><FeudPage /></Screen>} />
      <Route path="/wrestlers/:wrestlerId" element={<Screen><WrestlerPage /></Screen>} />
      <Route path="/puzzle" element={<Screen><PuzzlePage /></Screen>} />
      <Route path="/records" element={<Screen><RecordsPage /></Screen>} />
      <Route path="/meeting" element={<Screen><MeetingPage /></Screen>} />
      <Route path="/shows" element={<Screen><ShowsHubPage /></Screen>} />
      <Route path="/tournaments/:tournamentId?" element={<Screen><TournamentsPage /></Screen>} />
      <Route path="/watch/:worldId" element={<Screen><WatchPage /></Screen>} />
      <Route path="/join/:code" element={<Screen><JoinPage /></Screen>} />
      <Route path="*" element={<Navigate to="/setup" />} />
    </Routes>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={queryClient}>
      <AuthProvider>
        <GameProvider>
          <BrowserRouter>
            <HotSeatGate>
              <RealtimeProvider>
                <AppRoutes />
              </RealtimeProvider>
            </HotSeatGate>
          </BrowserRouter>
        </GameProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}
