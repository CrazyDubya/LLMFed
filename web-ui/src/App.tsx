import { BrowserRouter, Routes, Route, Navigate, useLocation } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { AuthProvider, useAuth } from './context/AuthContext';
import { GameProvider, useGame } from './context/GameContext';
import LoginPage from './pages/LoginPage';
import GameSetupPage from './pages/GameSetupPage';
import PromoterDashboard from './pages/PromoterDashboard';
import WrestlerDashboard from './pages/WrestlerDashboard';
import ShowViewerPage from './pages/ShowViewerPage';
import CardBuilderPage from './pages/CardBuilderPage';
import ShowsHubPage from './pages/ShowsHubPage';
import TournamentsPage from './pages/TournamentsPage';
import WatchPage from './pages/WatchPage';
import JoinPage from './pages/JoinPage';
import ShowPage from './pages/ShowPage';
import TitlePage from './pages/TitlePage';
import FeudPage from './pages/FeudPage';
import WrestlerPage from './pages/WrestlerPage';
import RecordsPage from './pages/RecordsPage';
import { useDocumentTitle } from './hooks/useDocumentTitle';

const queryClient = new QueryClient();

function ProtectedRoute({ children }: { children: React.ReactNode }) {
  const { user } = useAuth();
  const location = useLocation();
  // Come back here after signing in, so an invite link still works for someone signed out.
  if (!user) return <Navigate to="/login" state={{ from: location.pathname + location.search }} />;
  return <>{children}</>;
}

function GameRoute() {
  const { playerType } = useGame();
  if (playerType === 'promoter') return <PromoterDashboard />;
  if (playerType === 'wrestler') return <WrestlerDashboard />;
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
      <Route path="/login" element={<LoginPage />} />
      <Route path="/setup" element={<ProtectedRoute><GameSetupPage /></ProtectedRoute>} />
      <Route path="/promoter/:screen?" element={<ProtectedRoute><PromoterDashboard /></ProtectedRoute>} />
      <Route path="/wrestler" element={<ProtectedRoute><WrestlerDashboard /></ProtectedRoute>} />
      <Route path="/play" element={<ProtectedRoute><GameRoute /></ProtectedRoute>} />
      <Route path="/show/:showId" element={<ProtectedRoute><ShowViewerPage /></ProtectedRoute>} />
      <Route path="/show/:showId/book" element={<ProtectedRoute><CardBuilderPage /></ProtectedRoute>} />
      <Route path="/show/:showId/page" element={<ProtectedRoute><ShowPage /></ProtectedRoute>} />
      <Route path="/titles/:championshipId" element={<ProtectedRoute><TitlePage /></ProtectedRoute>} />
      <Route path="/feuds/:storylineId" element={<ProtectedRoute><FeudPage /></ProtectedRoute>} />
      <Route path="/wrestlers/:wrestlerId" element={<ProtectedRoute><WrestlerPage /></ProtectedRoute>} />
      <Route path="/records" element={<ProtectedRoute><RecordsPage /></ProtectedRoute>} />
      <Route path="/shows" element={<ProtectedRoute><ShowsHubPage /></ProtectedRoute>} />
      <Route path="/tournaments/:tournamentId?" element={<ProtectedRoute><TournamentsPage /></ProtectedRoute>} />
      <Route path="/watch/:worldId" element={<ProtectedRoute><WatchPage /></ProtectedRoute>} />
      <Route path="/join/:code" element={<ProtectedRoute><JoinPage /></ProtectedRoute>} />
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
            <AppRoutes />
          </BrowserRouter>
        </GameProvider>
      </AuthProvider>
    </QueryClientProvider>
  );
}
