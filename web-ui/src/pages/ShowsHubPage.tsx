import { SectionHeading } from '../components/ui';
/**
 * ShowsHub - central page listing all shows across the wrestling world.
 *
 * Updates automatically via WebSocket when shows complete.
 * Shows are sorted by date, with completed shows displaying ratings,
 * attendance, and financials.  Looks like a real wrestling results site.
 */

import { useCallback, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, Navigate } from 'react-router';
import { api, type ShowStatus } from '../api/client';
import { useGame } from '../context/GameContext';
import { useWorldSocket } from '../hooks/useWorldSocket';
import LiveFeed from '../components/LiveFeed';
import SchedulerControls from '../components/SchedulerControls';
import PPVCalendarPanel from '../components/PPVCalendarPanel';
import { formatDollars } from '../utils/currency';
import DreamMatchDrawer from '../components/DreamMatchDrawer';
import { getErrorMessage } from '../utils/errors';
import { backTarget } from '../utils/backTarget';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';

const pageSize = 25;
const pageButtonClass = 'rounded border border-gray-800 bg-panel px-3 py-1 text-gray-300 hover:border-gray-600 disabled:opacity-50';

type TickBurst = { covered: boolean; running: boolean; retry: boolean };

const typeColors: Record<string, string> = {
  weekly:  'bg-blue-900/50 text-blue-300',
  ppv:     'bg-amber-900/50 text-amber-300',
  special: 'bg-purple-900/50 text-purple-300',
};

function ratingStars(rating: number): string {
  const full = Math.floor(rating);
  const half = rating - full >= 0.25;
  return '\u2605'.repeat(full) + (half ? '\u00BD' : '');
}

export default function ShowsHubPage() {
  const { worldId } = useGame();
  if (!worldId) return <Navigate to="/setup" replace />;
  return <ShowsHub key={worldId} worldId={worldId} />;
}

function ShowsHub({ worldId }: { worldId: string }) {
  useDocumentTitle('Shows Hub');
  const queryClient = useQueryClient();
  const { federationId, playerType } = useGame();
  const ownFederation = playerType === 'promoter' ? federationId : null;
  const back = backTarget(playerType);
  const tickBurst = useRef<TickBurst | null>(null);
  const [filter, setFilter] = useState<ShowStatus>('all');
  const [page, setPage] = useState(0);
  const [dreaming, setDreaming] = useState(false);
  const closeDream = useCallback(() => setDreaming(false), []);
  // A promoter starts on their own shows; everyone else's are a pick away.
  const [promotionFilter, setPromotionFilter] = useState(ownFederation ?? '');
  const promotions = useQuery({
    queryKey: ['world-federations', worldId],
    queryFn: () => api.listFederations(worldId),
    retry: false,
  });
  const { data, error, isFetching, isPending, isPlaceholderData, refetch } = useQuery({
    queryKey: ['world-shows', worldId, promotionFilter, filter, page],
    queryFn: ({ signal }) => api.getWorldShowsPage(worldId, filter, pageSize, page * pageSize, promotionFilter || undefined, signal),
    placeholderData: (previous, previousQuery) => previousQuery?.queryKey[2] === promotionFilter ? previous : undefined,
    retry: false,
  });
  const totalPages = Math.ceil((data?.counts[filter] ?? 0) / pageSize);
  const calendarKey = ['world-ppv-calendar', worldId];
  const calendar = useQuery({
    queryKey: calendarKey,
    queryFn: ({ signal }) => api.getPPVCalendar(worldId, signal),
    retry: false,
  });
  const refreshCalendar = async () => {
    await queryClient.cancelQueries({ queryKey: calendarKey });
    await queryClient.invalidateQueries({ queryKey: calendarKey });
  };
  const calendarEntries = (calendar.data?.events ?? []).filter(event => !data?.shows.some(show =>
    show.show_type === 'ppv' && show.federation_id === event.federation_id
    && show.name === event.name && show.game_date === event.scheduled_date));
  const refreshShows = async () => {
    const queryKey = ['world-shows', worldId];
    const activeQuery = queryClient.getQueryCache().find({ queryKey, exact: false, type: 'active' });
    const previousUpdates = activeQuery?.state.dataUpdateCount;
    // An in-flight initial load may have started before the commit, too.
    void queryClient.cancelQueries({ queryKey, type: 'active' });
    await queryClient.invalidateQueries({ queryKey }, { throwOnError: true });
    return activeQuery?.state.dataUpdateCount !== previousUpdates;
  };

  const refreshBurst = async (burst: TickBurst) => {
    if (burst.covered) return;
    if (burst.running) {
      burst.retry = true;
      return;
    }

    burst.running = true;
    do {
      burst.retry = false;
      try {
        burst.covered = await refreshShows();
      } catch {
        // React Query exposes the error and the existing Retry button.
      }
    } while (tickBurst.current === burst && !burst.covered && burst.retry);
    burst.running = false;
  };

  const { connected, eventStore } = useWorldSocket(worldId, {
    onTick: event => {
      if (event.world_id && event.world_id !== worldId) return;
      void refreshCalendar();
      // Each tick frame opens a new burst, even if a snapshot restored an earlier tick.
      const burst = Number.isFinite(event.tick) ? { covered: false, running: false, retry: false } : null;
      tickBurst.current = burst;
      if (burst) void refreshBurst(burst);
      else void refreshShows().catch(() => {});
    },
    onShowCompleted: event => {
      if (event.world_id && event.world_id !== worldId) return;
      // The server broadcasts the committed tick before its completion notifications.
      if (tickBurst.current) void refreshBurst(tickBurst.current);
      else void refreshShows().catch(() => {});
    },
    onReconnect: () => {
      tickBurst.current = null;
      void refreshCalendar();
      void refreshShows().catch(() => {});
    },
  });

  const header = (
      <header className="bg-panel border-b border-gray-800 px-6 py-4">
        <div className="max-w-6xl mx-auto flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-2xl font-bold text-amber-400">Shows Hub</h1>
            <p className="text-sm text-gray-500">
              All wrestling shows across the universe
              <span className={`ml-2 inline-flex items-center gap-1 ${connected ? 'text-green-500' : 'text-red-500'}`}>
                <span className={`w-1.5 h-1.5 rounded-full ${connected ? 'bg-green-500 animate-pulse' : 'bg-red-500'}`} />
                {connected ? 'LIVE' : 'OFFLINE'}
              </span>
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-3">
            <Link to="/records" className="inline-flex min-h-11 items-center text-sm text-amber-300 hover:text-amber-200 hover:underline">
              Record Book
            </Link>
            <button
              type="button"
              onClick={() => setDreaming(true)}
              className="px-3 py-1.5 border border-gray-700 hover:border-amber-600 text-gray-200 text-sm rounded transition"
            >
              Dream Match
            </button>
            <Link to={back.to} className="inline-flex min-h-11 items-center text-sm text-gray-400 hover:text-gray-200">
              {back.label}
            </Link>
          </div>
        </div>
      </header>
  );
  return (
    <PageShell header={header}>
      {dreaming && <DreamMatchDrawer worldId={worldId} onClose={closeDream} />}

      <div className="max-w-6xl mx-auto px-6 mt-6">
        <PPVCalendarPanel
          worldId={worldId}
          federationId={playerType === 'promoter' ? federationId : null}
          gameDate={calendar.data?.current_game_date}
          events={calendarEntries}
          error={calendar.error}
          loading={calendar.isPending}
          refreshing={calendar.isFetching}
          onRefresh={refreshCalendar}
        />
        <div className="grid grid-cols-1 lg:grid-cols-4 gap-6">
          {/* Main content */}
          <div className="lg:col-span-3">
            {/* Filters */}
            <div className="mb-4 flex flex-wrap items-center gap-2">
              {(['all', 'completed', 'upcoming'] as const).map(f => (
                <button
                  key={f}
                  onClick={() => {
                    if (filter !== f) {
                      setFilter(f);
                      setPage(0);
                    }
                  }}
                  className={`px-4 py-1.5 text-sm rounded transition ${
                    filter === f
                      ? 'bg-amber-800 text-amber-200'
                      : 'bg-panel text-gray-400 hover:text-gray-200 border border-gray-800'
                  }`}
                >
                  {f.charAt(0).toUpperCase() + f.slice(1)}{' '}
                  {data && <span className="ml-1.5 text-xs">
                    {`(${data.counts[f]})`}
                  </span>}
                </button>
              ))}
              <label className="flex items-center gap-2 text-sm text-gray-400 sm:ml-auto">
                Promotion
                <select
                  value={promotionFilter}
                  onChange={event => {
                    setPromotionFilter(event.target.value);
                    setPage(0);
                  }}
                  className="rounded border border-gray-700 bg-panel px-3 py-1.5 text-gray-200"
                >
                  <option value="">All promotions</option>
                  {promotions.data?.map(promotion => (
                    <option key={promotion.id} value={promotion.id}>
                      {promotion.id === ownFederation ? `${promotion.name} (yours)` : promotion.name}
                    </option>
                  ))}
                </select>
              </label>
            </div>
            {promotions.isError && (
              <p role="alert" className="mb-4 text-sm text-red-400">
                Could not load promotions.{' '}
                <button type="button" className="underline" disabled={promotions.isFetching} onClick={() => void promotions.refetch()}>
                  Retry promotions
                </button>
              </p>
            )}

            {data && (totalPages > 1 || page > 0) && (
              <nav aria-label="Shows pagination" className="mb-4 flex items-center gap-3 text-sm text-gray-400">
                <button type="button" className={pageButtonClass} disabled={isPlaceholderData || page === 0}
                  onClick={() => setPage(Math.max(0, Math.min(page - 1, totalPages - 1)))}>
                  Previous
                </button>
                <span>{page < totalPages ? `Page ${page + 1} of ${totalPages}` : `${totalPages} pages`}</span>
                <button type="button" className={pageButtonClass} disabled={isPlaceholderData || page + 1 >= totalPages}
                  onClick={() => setPage(page + 1)}>
                  Next
                </button>
              </nav>
            )}

            {/* Shows grid */}
            {error !== null && (
              <div className="mb-4 rounded-lg border border-red-800/50 bg-red-900/20 p-4 text-sm text-red-400">
                <p role="alert">{data ? 'Could not refresh shows' : 'Could not load shows'}: {getErrorMessage(error)}</p>
                <button
                  type="button"
                  className={`mt-3 ${pageButtonClass}`}
                  disabled={isFetching}
                  onClick={() => void refetch()}
                >
                  Retry
                </button>
              </div>
            )}
            {isPending || isPlaceholderData ? (
              <div role="status" className="py-12 text-center text-gray-400">Loading shows...</div>
            ) : !data ? null : !data.shows.length ? (
              <div className="text-center text-gray-500 py-12 bg-panel rounded-lg border border-gray-800">
                {page > 0 ? 'This page is no longer available.'
                  : promotionFilter && promotionFilter === ownFederation
                    ? 'You have no shows here yet. Pick All promotions to see everyone else\'s.'
                    : 'No shows found.'}
              </div>
            ) : (
              <div className="space-y-3">
                {data.shows.map(show => (
                  <div key={show.id} className="paper flex flex-wrap items-center rounded-lg border border-gray-800 transition hover:border-gray-600">
                    <Link
                      to={`/show/${show.id}`}
                      className="block min-w-0 flex-1 rounded-lg overflow-hidden focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400"
                    >
                      <div className="flex items-center justify-between p-4">
                        {/* Left: show info */}
                        <div className="flex-1">
                          <div className="flex items-center gap-2 mb-1">
                            <span className={`px-2 py-0.5 rounded text-xs font-medium ${
                              typeColors[show.show_type] || 'bg-gray-800 text-gray-300'
                            }`}>
                              {show.show_type.toUpperCase()}
                            </span>
                            <SectionHeading as="h2" variant="display" className="text-xl tracking-wide text-gray-50">{show.name}</SectionHeading>
                            {show.is_canceled ? (
                              <span className="px-2 py-0.5 rounded text-xs bg-gray-800 text-gray-300">
                                CANCELED
                              </span>
                            ) : show.is_completed ? (
                              <span className="px-2 py-0.5 rounded text-xs bg-green-900/50 text-green-300">
                                COMPLETED
                              </span>
                            ) : show.booked_segments === 0 && (
                              <span className="px-2 py-0.5 rounded text-xs bg-red-900/50 text-red-300">
                                {show.federation_id === ownFederation ? 'EMPTY CARD' : 'NO MATCHES YET'}
                              </span>
                            )}
                          </div>
                          <div className="flex items-center gap-4 text-sm text-gray-400">
                            <span>{show.game_date}</span>
                            <span>{show.federation_name}</span>
                            {show.venue && <span>{show.venue}</span>}
                            {show.region && <span>{show.region}</span>}
                          </div>
                        </div>

                        {/* Right: stats (completed shows only) */}
                        {show.is_completed && (
                          <div className="flex items-center gap-6 text-right">
                            {show.overall_rating != null && (
                              <div>
                                <div className="text-amber-400 text-lg font-bold">
                                  {ratingStars(show.overall_rating)}
                                </div>
                                <div className="text-xs text-gray-500">{show.overall_rating.toFixed(1)}</div>
                              </div>
                            )}
                            {show.attendance != null && (
                              <div>
                                <div className="text-gray-50 font-semibold">
                                  {show.attendance.toLocaleString()}
                                </div>
                                <div className="text-xs text-gray-500">attendance</div>
                              </div>
                            )}
                            {show.gate_revenue != null && (
                              <div>
                                <div className="text-green-400 font-semibold">
                                  ${(show.gate_revenue / 1000).toFixed(0)}k
                                </div>
                                <div className="text-xs text-gray-500">gate</div>
                                {show.venue_cost != null && (
                                  <div className="text-xs text-gray-400">Room: {formatDollars(show.venue_cost)}</div>
                                )}
                              </div>
                            )}
                            {show.tv_rating != null && (
                              <div>
                                <div className="text-blue-400 font-semibold">
                                  {show.tv_rating.toFixed(1)}
                                </div>
                                <div className="text-xs text-gray-500">TV rating</div>
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    </Link>
                    {ownFederation && show.federation_id === ownFederation
                      && !show.is_completed && !show.is_canceled && (() => {
                        const action = show.booked_segments === 0 ? 'Build card' : 'Edit card';
                        return (
                          <Link
                            to={`/show/${show.id}/book`}
                            aria-label={`${action}: ${show.name}`}
                            className={`mx-4 my-2 inline-flex min-h-11 items-center ${show.booked_segments === 0
                              ? 'rounded bg-accent px-3 text-sm font-semibold text-white hover:bg-accent-hover'
                              : pageButtonClass}`}
                          >
                            {action}
                          </Link>
                        );
                      })()}
                  </div>
                ))}
              </div>
            )}
          </div>

          {/* Sidebar */}
          <aside aria-label="Show activity" className="space-y-4">
            <SchedulerControls />
            <LiveFeed eventStore={eventStore} connected={connected} />
          </aside>
        </div>
      </div>
    </PageShell>
  );
}
