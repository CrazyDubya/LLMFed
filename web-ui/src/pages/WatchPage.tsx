import { SectionHeading } from '../components/ui';
import { useEffect, useState } from 'react';
import { skipToken, useQuery } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router';
import { api } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { useRealtimeOptional } from '../context/RealtimeContext';
import { Boundary } from '../components/ui';
import PromotionWarPanel from '../components/PromotionWarPanel';
import FantasyPanel from '../components/FantasyPanel';
import PickemPanel from '../components/PickemPanel';
import LiveShowPanel from '../components/LiveShowPanel';
import LiveActivityStrip from '../components/LiveActivityStrip';
import NotificationBell from '../components/NotificationBell';
import SeasonPanel from '../components/SeasonPanel';
import ContestPanel from '../components/ContestPanel';
import HistoryPanel from '../components/HistoryPanel';
import YearInMotion from '../components/YearInMotion';
import MagazinePanel from '../components/MagazinePanel';
import { getErrorMessage } from '../utils/errors';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';

const archivePageSize = 10;
const archiveButtonClass = 'rounded border border-gray-800 px-3 py-1 text-xs text-gray-300 hover:border-gray-600 disabled:opacity-50';

function ShowArchiveList({ worldId, status }: { worldId: string; status: 'completed' | 'upcoming' }) {
  const [page, setPage] = useState(0);
  const completed = status === 'completed';
  const title = completed ? 'Completed results' : 'Upcoming booked cards';
  const titleId = `watch-shows-${status}`;
  const { data, isPending, isError, isFetching, refetch } = useQuery({
    queryKey: ['watchShows', worldId, status, page],
    queryFn: ({ signal }) => api.getWorldShowsPage(
      worldId, status, archivePageSize, page * archivePageSize, undefined, signal, !completed,
    ),
    retry: false,
  });
  const hasNext = (page + 1) * archivePageSize < (data?.counts[status] ?? 0);

  return (
    <section aria-labelledby={titleId} className="rounded-lg border border-gray-800 bg-inset p-4">
      <h3 id={titleId} className="mb-2 text-sm font-semibold text-gray-300">{title}</h3>
      {isPending && <p className="text-sm text-gray-400">Loading shows...</p>}
      {isError && (
        <div className="flex flex-wrap items-center gap-2">
          <p role="alert" className="text-sm text-red-400">Could not load {title.toLowerCase()}.</p>
          <button type="button" onClick={() => void refetch()} disabled={isFetching} className={archiveButtonClass}>
            Retry
          </button>
        </div>
      )}
      {!isError && data?.shows.length === 0 && (
        <p className="text-sm text-gray-400">{page > 0 ? 'No shows on this page.' : `No ${title.toLowerCase()} yet.`}</p>
      )}
      <ul className="divide-y divide-gray-800">
        {data?.shows.map(show => (
          <li key={show.id} className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 py-2">
            <div>
              <Link
                to={`/show/${show.id}?watch=${encodeURIComponent(worldId)}`}
                className="text-sm font-medium text-amber-300 hover:text-amber-200 hover:underline"
              >
                {show.name}
              </Link>
              <p className="text-xs text-gray-400">{show.federation_name} · {show.game_date}</p>
            </div>
            {completed ? show.overall_rating != null && (
              <span className="text-xs text-gray-300">Rating: {show.overall_rating.toFixed(1)}</span>
            ) : (
              <span className="text-xs text-gray-300">
                {show.booked_segments} booked {show.booked_segments === 1 ? 'segment' : 'segments'}
              </span>
            )}
          </li>
        ))}
      </ul>
      {(page > 0 || hasNext) && (
        <div className="mt-3 flex items-center justify-between gap-2">
          <button type="button" disabled={page === 0} onClick={() => setPage(page - 1)} className={archiveButtonClass}>
            Previous
          </button>
          <span className="text-xs text-gray-400">Page {page + 1}</span>
          <button type="button" disabled={!hasNext} onClick={() => setPage(page + 1)} className={archiveButtonClass}>
            Next
          </button>
        </div>
      )}
    </section>
  );
}

/** A world you watch: its shows, standings and news, with nothing to play. */
export default function WatchPage() {
  const { worldId } = useParams<{ worldId: string }>();
  const { user } = useAuth();
  const realtime = useRealtimeOptional();
  const registerWorldTarget = realtime?.registerWorldTarget;
  const navigate = useNavigate();
  const [leaving, setLeaving] = useState(false);
  const [leaveError, setLeaveError] = useState('');

  useEffect(() => {
    if (!registerWorldTarget || !worldId) return;
    return registerWorldTarget(worldId);
  }, [registerWorldTarget, worldId]);

  const world = useQuery({
    queryKey: ['watchWorld', worldId],
    queryFn: worldId ? ({ signal }) => api.getWorld(worldId, signal) : skipToken,
    retry: false,
  });
  const worldName = world.data?.name?.trim();
  useDocumentTitle(worldName ? `Watch ${worldName}` : 'Watch World');
  const news = useQuery({
    queryKey: ['watchNews', worldId, world.data?.current_game_date],
    queryFn: worldId ? ({ signal }) => api.getNews(worldId, { limit: 15 }, signal) : skipToken,
    retry: false,
  });

  const stopWatching = async () => {
    if (!worldId || !user || leaving) return;
    setLeaving(true);
    setLeaveError('');
    try {
      await api.stopWatching(worldId, user.id);
      navigate('/setup');
    } catch (err) {
      setLeaveError(getErrorMessage(err));
      setLeaving(false);
    }
  };

  if (!worldId) return null;
  const articles = Array.isArray(news.data) ? news.data : [];

  const header = (
    <header className="px-8 pt-8">
      <div className="max-w-4xl mx-auto flex flex-wrap items-center justify-between gap-3 mb-6">
        <div>
          <p className="text-xs uppercase tracking-wide text-gray-500">Watching</p>
          <h1 className="text-2xl font-bold text-amber-400">{world.data?.name ?? 'Shared world'}</h1>
          {world.data && <p className="text-sm text-gray-400">{world.data.current_game_date}</p>}
        </div>
          <NotificationBell />
          <Link to={`/records?world=${encodeURIComponent(worldId)}`} className="px-3 py-1.5 text-amber-300">Record Book</Link>
        <div className="flex gap-2">
          <button
            type="button"
            onClick={() => navigate('/setup')}
            className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-gray-200 text-sm rounded"
          >
            Back
          </button>
          <button
            type="button"
            onClick={stopWatching}
            disabled={leaving}
            className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 disabled:opacity-50 text-red-300 text-sm rounded"
          >
            {leaving ? 'Leaving...' : 'Stop watching'}
          </button>
        </div>
      </div>
    </header>
  );

  return (
    <PageShell header={header} mainClassName="px-8 pb-8">
      <div className="max-w-4xl mx-auto">

        <LiveActivityStrip worldId={worldId} className="mb-6" />

        {world.isError && (
          <p role="alert" className="text-red-400 text-sm mb-4">
            Could not open this world: {getErrorMessage(world.error)}
          </p>
        )}
        {leaveError && <p role="alert" className="text-red-400 text-sm mb-4">{leaveError}</p>}

        <section aria-labelledby="watch-show-archive" className="mb-6">
          <SectionHeading as="h2" variant="display" id="watch-show-archive" className="mb-3 text-lg font-semibold text-gray-200">Show archive</SectionHeading>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <ShowArchiveList key={`completed-${worldId}`} worldId={worldId} status="completed" />
            <ShowArchiveList key={`upcoming-${worldId}`} worldId={worldId} status="upcoming" />
          </div>
        </section>

        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <section className="lg:col-span-2 bg-inset border border-gray-800 rounded-lg p-4">
            <SectionHeading as="h2" variant="display" className="text-sm font-semibold text-gray-300 mb-3">News</SectionHeading>
            {news.isError && <p role="alert" className="text-xs text-red-400">Could not load the news.</p>}
            {!news.isError && articles.length === 0 && (
              <p className="text-xs text-gray-500">{news.isPending ? 'Loading news...' : 'No news yet.'}</p>
            )}
            <ul className="space-y-3">
              {articles.map(a => (
                <li key={a.id}>
                  <p className="text-sm text-white">{a.headline}</p>
                  <p className="text-xs text-gray-500">{a.game_date} · {a.category}</p>
                  <p className="text-xs text-gray-400 mt-1">{a.body}</p>
                </li>
              ))}
            </ul>
          </section>
          <div className="space-y-4">
            <Boundary name="the live show"><LiveShowPanel worldId={worldId} dayKey={world.data?.current_game_date} /></Boundary>
            <Boundary name="the pick'em"><PickemPanel worldId={worldId} dayKey={world.data?.current_game_date} /></Boundary>
            <Boundary name="fantasy teams"><FantasyPanel worldId={worldId} dayKey={world.data?.current_game_date} /></Boundary>
            <Boundary name="season"><SeasonPanel worldId={worldId} dayKey={world.data?.current_game_date} /></Boundary>
            <Boundary name="contest"><ContestPanel worldId={worldId} dayKey={world.data?.current_game_date} /></Boundary>
            <Boundary name="year in motion"><YearInMotion worldId={worldId} dayKey={world.data?.current_game_date} /></Boundary>
            <Boundary name="magazine"><MagazinePanel worldId={worldId} dayKey={world.data?.current_game_date} /></Boundary>
            <Boundary name="history"><HistoryPanel worldId={worldId} /></Boundary>
            <Boundary name="promotion war"><PromotionWarPanel worldId={worldId} dayKey={world.data?.current_game_date} /></Boundary>
          </div>
        </div>
      </div>
    </PageShell>
  );
}
