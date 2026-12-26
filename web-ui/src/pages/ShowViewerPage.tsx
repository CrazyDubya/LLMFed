import { Fragment, useState } from 'react';
import { useQueries, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useParams, useSearchParams } from 'react-router-dom';
import { useGame } from '../context/GameContext';
import { backTarget } from '../utils/backTarget';
import { api, ApiError, type HouseShowReport, type MatchCommentary, type ShowSummary, type SlotFormat } from '../api/client';
import GuestBooth from '../components/GuestBooth';
import MyStars from '../components/MyStars';
import RadioMode from '../components/RadioMode';
import RingView from '../components/RingView';
import RevoicePanel from '../components/RevoicePanel';
import { Boundary } from '../components/ui';
import { useWorldSocket } from '../hooks/useWorldSocket';
import ChantMeter from '../components/ChantMeter';
import CommentaryBoothModal from '../components/CommentaryBoothModal';
import PostMatchInterviewPanel from '../components/PostMatchInterviewPanel';
import ProvenanceBadge from '../components/ProvenanceBadge';
import QuarterHourChart from '../components/QuarterHourChart';
import HouseShowReportPanel from '../components/HouseShowReportPanel';
import { linesBySpot } from '../utils/commentary';
import { eliminationLine, entryLine, type MatchOrder } from '../utils/matchOrder';
import { phaseLabel, storySummary, type MatchStory } from '../utils/matchStory';
import { getErrorMessage } from '../utils/errors';
import { formatMatchup, type MatchParticipant } from '../utils/matchup';
import { formatPromo, formatPromoTurn, type PromoDetails } from '../utils/promo';
import { formatSlot } from '../utils/showSlots';

interface Segment extends PromoDetails {
  id: string;
  position: number;
  segment_type: string;
  match_id: string | null;
  slot?: SlotFormat | null;
  planned_duration_minutes: number;
  actual_duration_minutes: number | null;
  rating: number | null;
  crowd_reaction: string | null;
  is_completed: boolean;
  participants: MatchParticipant[];
}

interface MatchResult {
  id: string;
  match_type: string;
  stipulation: string | null;
  is_title_match: boolean;
  winner_id: string | null;
  finish_type: string | null;
  finish_description: string | null;
  match_rating: number | null;
  crowd_heat: number;
  duration_minutes: number | null;
  is_completed: boolean;
}

interface PlayByPlaySpot {
  index?: number;
  tick: number;
  move: string;
  move_type: string;
  damage: number;
  reversed: boolean;
  is_near_fall: boolean;
  is_finisher: boolean;
  is_finish: boolean;
  crowd_reaction: string;
  highlight_tier: number;
  description: string;
  phase?: string;
  attacker?: string | null;
  defender?: string | null;
}

type PlayByPlayState =
  | { status: 'loading' | 'error' }
  | { status: 'loaded'; spots: PlayByPlaySpot[]; commentary: MatchCommentary | null; story: MatchStory | null;
      order: MatchOrder | null; highlightsKept: boolean };

type Show = Pick<ShowSummary,
  'name' | 'game_date' | 'venue' | 'show_type' | 'is_completed' | 'is_canceled' |
  'overall_rating' | 'attendance' | 'gate_revenue' | 'tv_rating' | 'region' | 'venue_cost' | 'quarter_hours'
> & { world_id: string; federation_id?: string };

export default function ShowViewerPage() {
  const { showId } = useParams<{ showId: string }>();
  const [searchParams] = useSearchParams();
  const { playerType, federationId } = useGame();
  const watchWorldId = searchParams.get('watch');
  const watchBack = watchWorldId
    ? { to: `/watch/${encodeURIComponent(watchWorldId)}`, label: 'Back to Watch' }
    : null;
  const back = watchBack ?? backTarget(playerType);
  const queryClient = useQueryClient();
  const [playByPlay, setPlayByPlay] = useState<Record<string, PlayByPlayState>>({});
  const [expandedMatches, setExpandedMatches] = useState<Record<string, 'highlights' | 'full' | null>>({});
  const [commentaryOff, setCommentaryOff] = useState<Record<string, boolean>>({});
  const [boothModalOpen, setBoothModalOpen] = useState(false);
  const [boothSavedNotice, setBoothSavedNotice] = useState<string | null>(null);
  const cardQueryKey = ['show-card', showId];
  const { data, error, isPending } = useQuery<{ show: Show; segments: Segment[]; house_report?: HouseShowReport | null }>({
    queryKey: cardQueryKey,
    queryFn: ({ signal }) => api.getShowCard(showId!, signal),
    enabled: !!showId,
    retry: false,
    refetchOnWindowFocus: false,
    refetchOnReconnect: false,
  });
  const { show: showData, segments = [], house_report: houseReport } = data ?? {};
  const matchIds = [...new Set(segments.flatMap(seg => seg.match_id ? [seg.match_id] : []))];
  const matchQueries = useQueries({
    queries: matchIds.map(matchId => ({
      queryKey: [...cardQueryKey, 'match', matchId],
      queryFn: ({ signal }): Promise<MatchResult> => api.getMatch(matchId, signal),
      retry: false,
      refetchOnWindowFocus: false,
      refetchOnReconnect: false,
    })),
  });
  const matchesById = new Map(matchIds.map((matchId, i) => [matchId, matchQueries[i]]));
  const hasCompletedMatch = matchQueries.some(q => q.data?.is_completed);
  const { data: audience } = useQuery({
    queryKey: ['federation-audience-current', showData?.world_id, showData?.federation_id],
    queryFn: () => api.getFederationAudienceCurrent(showData!.world_id, showData!.federation_id!),
    enabled: !!showData?.world_id && !!showData?.federation_id && hasCompletedMatch,
    retry: false,
    refetchOnWindowFocus: false,
    staleTime: 5 * 60 * 1000,
  });
  const fanMix = audience
    ? Object.fromEntries(Object.entries(audience.segments).map(([name, seg]) => [name, seg.population]))
    : null;
  const pendingShow = showData?.is_completed === false && !showData.is_canceled ? showData : null;
  const canEditBooth = playerType === 'promoter'
    && !!federationId
    && !!showData?.federation_id
    && showData.federation_id === federationId;

  useWorldSocket(pendingShow?.world_id ?? null, {
    onMessage: event => {
      if (!pendingShow || (event.world_id && event.world_id !== pendingShow.world_id)) return;
      // The welcome frame also catches ticks missed before connecting or during a disconnect.
      if (event.type === 'connected' ||
          (event.type === 'tick' && (!event.game_date || event.game_date >= pendingShow.game_date))) {
        const cardAndMatchQueries = { queryKey: cardQueryKey };
        void queryClient.cancelQueries(cardAndMatchQueries)
          .then(() => queryClient.invalidateQueries(cardAndMatchQueries));
      }
    },
  });

  const loadPlayByPlay = async (matchId: string) => {
    const request = playByPlay[matchId];
    if (request?.status === 'loading' || request?.status === 'loaded') return;

    setPlayByPlay(prev => ({ ...prev, [matchId]: { status: 'loading' } }));
    try {
      const data = await api.getPlayByPlay(matchId, false);
      setPlayByPlay(prev => ({
        ...prev,
        [matchId]: {
          status: 'loaded',
          spots: (data.spots || []) as unknown as PlayByPlaySpot[],
          commentary: data.commentary ?? null,
          story: data.story ?? null,
          order: data.order ?? null,
          highlightsKept: data.highlights_kept ?? false,
        },
      }));
    } catch {
      setPlayByPlay(prev => ({ ...prev, [matchId]: { status: 'error' } }));
    }
  };

  const togglePlayByPlay = (matchId: string, mode: 'highlights' | 'full') => {
    const current = expandedMatches[matchId];
    if (current === mode) {
      setExpandedMatches(prev => ({ ...prev, [matchId]: null }));
      return;
    }
    setExpandedMatches(prev => ({ ...prev, [matchId]: mode }));

    void loadPlayByPlay(matchId);
  };

  const getSpotStyle = (spot: PlayByPlaySpot) => {
    if (spot.is_finisher || spot.is_finish) return 'border-l-red-500 bg-red-900/10';
    if (spot.is_near_fall) return 'border-l-amber-500 bg-amber-900/10';
    if (spot.reversed) return 'border-l-blue-500 bg-blue-900/10';
    if (spot.damage >= 10) return 'border-l-orange-500 bg-orange-900/10';
    return 'border-l-gray-700 bg-transparent';
  };

  const ratingStars = (rating: number | null) => {
    if (!rating) return '';
    const full = Math.floor(rating);
    const half = rating - full >= 0.25;
    return '*'.repeat(full) + (half ? '1/2' : '') + ` (${rating.toFixed(1)})`;
  };

  const crowdColor = (reaction: string | null) => {
    if (!reaction) return 'text-gray-400';
    if (reaction === 'pop') return 'text-green-400';
    if (reaction === 'heat') return 'text-red-400';
    if (reaction === 'rejected') return 'text-orange-400';
    if (reaction === 'silence') return 'text-gray-500';
    return 'text-yellow-400';
  };

  if (isPending) {
    return (
      <div className="min-h-screen bg-surface flex items-center justify-center text-gray-400">
        Loading show...
      </div>
    );
  }

  if (error && (!showData || (error instanceof ApiError && error.status === 404))) {
    return (
      <div className="min-h-screen bg-surface">
        <div className="max-w-4xl mx-auto px-6 pt-6">
          <p role="alert" className="bg-red-900/30 border border-red-800 rounded p-3 text-red-400 text-sm">
            {getErrorMessage(error)}
          </p>
          <Link to={watchBack?.to ?? '/shows'} className="inline-block mt-4 text-sm text-amber-400 hover:text-amber-300">
            {watchBack?.label ?? 'Back to Shows Hub'}
          </Link>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-surface">
      <header className="bg-panel border-b border-gray-800 px-4 py-3 sm:px-6 sm:py-4">
        <div className="max-w-4xl mx-auto flex items-start justify-between gap-3">
          <div className="min-w-0">
            <h1 className="text-xl font-bold text-amber-400 sm:text-2xl">{showData?.name || 'Show'}</h1>
            <p className="text-sm text-gray-400">
              {showData?.game_date} | {showData?.venue} | {showData?.show_type}
              {showData?.is_completed && (
                <span className="ml-2 text-amber-300">
                  Rating: {showData.overall_rating} | Attendance: {showData.attendance?.toLocaleString()}
                </span>
              )}
            </p>
          </div>
          <div className="flex shrink-0 flex-col items-end">
            <Link to={back.to} className="inline-flex min-h-11 items-center text-sm text-gray-400 hover:text-gray-200">
              {back.label}
            </Link>
            {showId && (
              <Link to={`/show/${showId}/page`} className="text-xs text-amber-400 hover:text-amber-300">
                Poster and share page
              </Link>
            )}
            {canEditBooth && (
              <button
                type="button"
                onClick={() => setBoothModalOpen(true)}
                className="mt-1 text-xs font-semibold uppercase tracking-wide text-amber-400 hover:text-amber-300 underline-offset-2 hover:underline"
              >
                Edit booth
              </button>
            )}
          </div>
        </div>
      </header>

      {boothSavedNotice && (
        <div className="max-w-4xl mx-auto px-6 mt-4">
          <p role="status" className="bg-amber-950/40 border border-amber-800/60 rounded p-2.5 text-amber-200 text-xs">
            {boothSavedNotice}
          </p>
        </div>
      )}

      {error && (
        <div className="max-w-4xl mx-auto px-6 mt-4">
          <div className="bg-red-900/30 border border-red-800 rounded p-3 text-red-400 text-sm">
            {getErrorMessage(error)}
          </div>
        </div>
      )}

      <div className="max-w-4xl mx-auto px-6 mt-6 space-y-4">
        {showData?.is_canceled ? (
          <div className="rounded-lg border border-gray-800 bg-panel p-6 text-center">
            <h2 className="mb-2 text-lg font-bold text-white">Show Canceled</h2>
            <p className="text-sm text-gray-400">Nothing was booked for this show. It did not run or earn revenue.</p>
          </div>
        ) : segments.length === 0 && (
          <div className="text-center text-gray-500 py-12">
            No segments on this show yet.
          </div>
        )}

        {showId && showData?.is_completed && !watchWorldId && (
          <Boundary name="re-voice"><RevoicePanel showId={showId} onChanged={() => setPlayByPlay({})} /></Boundary>
        )}

        {segments.map((seg, idx) => {
          const matchQuery = seg.match_id ? matchesById.get(seg.match_id) : undefined;
          const match = matchQuery?.isError ? undefined : matchQuery?.data;
          const replay = match ? playByPlay[match.id] : undefined;

          return (
            <div
              key={seg.id}
              className="bg-panel rounded-lg border border-gray-800 overflow-hidden"
            >
              {/* Segment header */}
              <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-4 py-3 bg-surface/50 border-b border-gray-800">
                <div className="flex items-center gap-3">
                  <span className="text-gray-500 text-xs font-mono">#{idx + 1}</span>
                  <span className={`px-2 py-0.5 rounded text-xs font-medium ${
                    seg.segment_type === 'match' ? 'bg-amber-900/50 text-amber-300' :
                    seg.segment_type === 'promo' ? 'bg-purple-900/50 text-purple-300' :
                    seg.segment_type === 'angle' ? 'bg-red-900/50 text-red-300' :
                    'bg-gray-800 text-gray-300'
                  }`}>
                    {seg.segment_type.toUpperCase()}
                  </span>
                  {match?.is_title_match && (
                    <span className="px-2 py-0.5 rounded text-xs bg-yellow-900/50 text-yellow-300">
                      TITLE MATCH
                    </span>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
                  {seg.rating && (
                    <span className="text-amber-400 font-mono">{ratingStars(seg.rating)}</span>
                  )}
                  {seg.actual_duration_minutes && (
                    <span className="text-gray-500">{seg.actual_duration_minutes}min</span>
                  )}
                  {seg.crowd_reaction && (
                    <span className={crowdColor(seg.crowd_reaction)}>
                      {seg.crowd_reaction}
                    </span>
                  )}
                </div>
              </div>

              {/* Segment body */}
              <div className="px-4 py-4">
                {seg.segment_type === 'match' && seg.participants.length > 0 && (
                  <p className="text-white text-lg font-semibold mb-1">
                    {formatMatchup(seg.participants)}
                  </p>
                )}
                {seg.segment_type === 'match' && match ? (
                  <div>
                    <div className="flex items-center justify-between mb-3">
                      <span className="text-gray-400 text-sm">{match.match_type} match</span>
                      {match.stipulation && (
                        <span className="text-sm text-purple-400">{match.stipulation}</span>
                      )}
                    </div>

                    {match.is_completed && match.finish_description ? (
                      <div className="mt-2">
                        <p className="text-white text-lg leading-relaxed">
                          {match.finish_description}
                        </p>
                        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 mt-3 text-sm text-gray-400">
                          <span>Finish: {match.finish_type}</span>
                          <span>Duration: {match.duration_minutes}min</span>
                          <span>Crowd Heat: {match.crowd_heat}</span>
                          {match.match_rating && (
                            <span className="text-amber-400">
                              {ratingStars(match.match_rating)}
                            </span>
                          )}
                        </div>

                        <ChantMeter
                          matchId={match.id}
                          crowdHeat={match.crowd_heat}
                          rating={match.match_rating}
                          finishType={match.finish_type}
                          isTitleMatch={match.is_title_match}
                          stipulation={match.stipulation}
                          winnerName={seg.participants.find(p => p.wrestler_id === match.winner_id)?.name ?? null}
                          fanMix={fanMix}
                        />

                        <Boundary name="your stars"><MyStars matchId={match.id} /></Boundary>

                        {/* Play-by-play controls */}
                        <div className="flex gap-2 mt-3">
                          <button
                            onClick={() => togglePlayByPlay(match.id, 'highlights')}
                            className={`px-3 py-1 text-xs rounded border transition ${
                              expandedMatches[match.id] === 'highlights'
                                ? 'bg-amber-700 border-amber-600 text-white'
                                : 'border-gray-700 text-gray-400 hover:text-gray-200 hover:border-gray-500'
                            }`}
                          >
                            Highlights
                          </button>
                          <button
                            onClick={() => togglePlayByPlay(match.id, 'full')}
                            className={`px-3 py-1 text-xs rounded border transition ${
                              expandedMatches[match.id] === 'full'
                                ? 'bg-amber-700 border-amber-600 text-white'
                                : 'border-gray-700 text-gray-400 hover:text-gray-200 hover:border-gray-500'
                            }`}
                          >
                            Full Play-by-Play
                          </button>
                        </div>

                        {/* Play-by-play content */}
                        {expandedMatches[match.id] && replay?.status === 'loading' && (
                          <p role="status" className="mt-3 text-sm text-gray-400">Loading play-by-play...</p>
                        )}
                        {expandedMatches[match.id] && replay?.status === 'error' && (
                          <div className="mt-3 rounded-lg border border-red-800/50 bg-red-900/20 p-4 text-sm text-red-400">
                            <p role="alert">Could not load play-by-play.</p>
                            <button
                              type="button"
                              className="mt-3 rounded border border-gray-800 bg-panel px-3 py-1 text-gray-300 hover:border-gray-600"
                              onClick={() => void loadPlayByPlay(match.id)}
                            >
                              Retry
                            </button>
                          </div>
                        )}
                        {expandedMatches[match.id] && replay?.status === 'loaded' && (() => {
                          const booth = commentaryOff[match.id] ? null : replay.commentary;
                          const calls = linesBySpot(booth);
                          return (
                            <div className="mt-3">
                              {replay.commentary && (
                                <label className="flex items-center gap-2 text-xs text-gray-400">
                                  <input
                                    type="checkbox"
                                    checked={!commentaryOff[match.id]}
                                    onChange={event => setCommentaryOff(prev => ({
                                      ...prev, [match.id]: !event.target.checked,
                                    }))}
                                  />
                                  Commentary
                                </label>
                              )}
                              {!replay.spots.some(spot => spot.move_type === 'scene') && (
                                <Boundary name="ring view"><RingView spots={replay.spots} people={seg.participants.filter(p => p.role === 'competitor').map(p => ({ id: p.wrestler_id, name: p.name, team: p.team }))} /></Boundary>
                              )}
                              <Boundary name="radio"><RadioMode spots={replay.spots} booth={booth} /></Boundary>
                              {booth && (
                                <section aria-label="Commentary intro" className="mt-2 space-y-1 text-sm">
                                  <div className="flex flex-wrap items-center justify-between gap-2">
                                    <div className="flex flex-wrap items-center gap-2">
                                      <p className="text-xs text-gray-500">
                                        On the call: {booth.team.pbp.name} and {booth.team.color.name}
                                      </p>
                                      <ProvenanceBadge source={booth.source} />
                                    </div>
                                    {canEditBooth && (
                                      <button
                                        type="button"
                                        onClick={() => setBoothModalOpen(true)}
                                        className="text-[11px] font-semibold uppercase tracking-wide text-amber-400 hover:text-amber-300"
                                      >
                                        Edit booth
                                      </button>
                                    )}
                                  </div>
                                  {booth.intro.map((line, i) => (
                                    <p key={i} className="text-gray-300">
                                      <span className="font-semibold text-sky-300">{line.name}:</span> {line.line}
                                    </p>
                                  ))}
                                </section>
                              )}
                              {replay.highlightsKept && (
                                <p className="mt-2 text-xs text-gray-400">
                                  Matches over a year old keep their highlights only, unless they were classics.
                                </p>
                              )}
                              <div className="mt-2 space-y-1 max-h-96 overflow-y-auto">
                                {replay.spots
                                  .map((spot, i) => ({ spot, index: spot.index ?? i }))
                                  .filter(({ spot, index }) =>
                                    expandedMatches[match.id] === 'full' || spot.highlight_tier >= 2 || calls.has(index)
                                  )
                                  .map(({ spot, index }, shown, list) => (
                                    <Fragment key={index}>
                                    {phaseLabel(spot.phase) && spot.phase !== list[shown - 1]?.spot.phase && (
                                      <p className="pt-2 text-xs font-semibold uppercase tracking-wide text-gray-500">
                                        {phaseLabel(spot.phase)}
                                      </p>
                                    )}
                                    <div
                                      className={`border-l-2 pl-3 py-1 text-sm ${getSpotStyle(spot)}`}
                                    >
                                      <span className="text-gray-500 text-xs mr-2">
                                        {spot.tick}:00
                                      </span>
                                      <span className={
                                        spot.is_finisher || spot.is_finish ? 'text-red-300 font-bold' :
                                        spot.is_near_fall ? 'text-amber-300' :
                                        spot.reversed ? 'text-blue-300' :
                                        'text-gray-300'
                                      }>
                                        {spot.description}
                                      </span>
                                      {spot.crowd_reaction && (
                                        <span className="text-green-500 text-xs ml-2">
                                          {spot.crowd_reaction}
                                        </span>
                                      )}
                                      {calls.get(index)?.map((line, j) => (
                                        <p
                                          key={j}
                                          className={`mt-1 text-xs ${line.speaker === 'color' ? 'text-purple-300' : 'text-sky-300'}`}
                                        >
                                          <span className="font-semibold">{line.name}:</span> {line.line}
                                        </p>
                                      ))}
                                    </div>
                                    </Fragment>
                                  ))
                                }
                              </div>
                              {entryLine(replay.order) && (
                                <p className="mt-2 text-sm text-gray-300">
                                  <span className="font-semibold text-gray-400">Entrances:</span> {entryLine(replay.order)}
                                </p>
                              )}
                              {eliminationLine(replay.order) && (
                                <p className="mt-2 text-sm text-gray-300">
                                  <span className="font-semibold text-gray-400">Eliminated:</span>{' '}
                                  {eliminationLine(replay.order)}
                                </p>
                              )}
                              {storySummary(replay.story) && (
                                <p className="mt-2 text-sm text-gray-300">
                                  <span className="font-semibold text-gray-400">Story:</span> {storySummary(replay.story)}
                                </p>
                              )}
                              {booth?.recap && (
                                <p className="mt-2 text-sm text-gray-300">
                                  <span className="font-semibold text-gray-400">Recap:</span> {booth.recap}
                                </p>
                              )}
                              {booth?.report && (
                                <p className="mt-2 text-sm text-gray-300">
                                  <span className="font-semibold text-gray-400">Match report:</span> {booth.report}
                                </p>
                              )}
                              <Boundary name="guest booth">
                                <GuestBooth matchId={match.id} guests={replay.commentary?.guests ?? []} canCall={!watchWorldId} />
                              </Boundary>
                            </div>
                          );
                        })()}
                      </div>
                    ) : showData?.is_completed && !match.is_completed ? (
                      <p className="text-gray-400">Did not run</p>
                    ) : (
                      <p className="text-yellow-400">Awaiting simulation...</p>
                    )}
                  </div>
                ) : seg.segment_type === 'match' && matchQuery ? (
                  <div>
                    {seg.is_completed ? (
                      <p className="text-gray-400">Match completed</p>
                    ) : showData?.is_completed ? (
                      <p className="text-gray-400">Did not run</p>
                    ) : (
                      <p className="text-yellow-400">Awaiting simulation...</p>
                    )}
                    {matchQuery.isError ? (
                      <div className="mt-3 rounded-lg border border-red-800/50 bg-red-900/20 p-4 text-sm text-red-400">
                        <p role="alert">Could not load match details.</p>
                        <button
                          type="button"
                          className="mt-3 rounded border border-gray-800 bg-panel px-3 py-1 text-gray-300 hover:border-gray-600 disabled:opacity-50"
                          disabled={matchQuery.isFetching}
                          onClick={() => void matchQuery.refetch()}
                        >
                          {matchQuery.isFetching ? 'Retrying...' : 'Retry'}
                        </button>
                      </div>
                    ) : (
                      <p role="status" className="mt-3 text-sm text-gray-400">Loading match details...</p>
                    )}
                  </div>
                ) : seg.slot ? (
                  <p className="text-gray-300">{formatSlot(seg.segment_type, seg.slot, seg.planned_duration_minutes)}</p>
                ) : seg.segment_type === 'promo' ? (
                  <div className="space-y-1">
                    <p className="text-gray-300">{formatPromo(seg)}</p>
                    {formatPromoTurn(seg) && <p className="text-sm font-medium text-purple-300">{formatPromoTurn(seg)}</p>}
                  </div>
                ) : (
                  <p className="text-gray-300">{seg.description || seg.segment_type}</p>
                )}
              </div>
            </div>
          );
        })}

        {/* Show summary */}
        {showData?.is_completed && segments.length > 0 && (
          <div className="bg-panel rounded-lg border border-amber-800/50 p-6 text-center">
            <h3 className="text-amber-400 text-lg font-bold mb-2">Show Complete</h3>
            {showData.region && <p className="mb-3 text-sm text-gray-400">Market: {showData.region}</p>}
            <div className="flex flex-wrap justify-center gap-8 text-sm">
              <div>
                <span className="text-gray-400">Overall Rating</span>
                <div className="text-2xl text-amber-400 font-bold">{showData.overall_rating}</div>
              </div>
              <div>
                <span className="text-gray-400">Attendance</span>
                <div className="text-2xl text-white font-bold">{showData.attendance?.toLocaleString()}</div>
              </div>
              {showData.gate_revenue && (
                <div>
                  <span className="text-gray-400">Gate Revenue</span>
                  <div className="text-2xl text-green-400 font-bold">
                    ${showData.gate_revenue.toLocaleString(undefined, { maximumFractionDigits: 0 })}
                  </div>
                </div>
              )}
              {showData.venue_cost != null && (
                <div>
                  <span className="text-gray-400">Room Cost</span>
                  <div className="text-2xl text-white font-bold">${showData.venue_cost.toLocaleString()}</div>
                </div>
              )}
              {showData.tv_rating && (
                <div>
                  <span className="text-gray-400">TV Rating</span>
                  <div className="text-2xl text-blue-400 font-bold">{showData.tv_rating}</div>
                </div>
              )}
            </div>
            {showData.quarter_hours && <QuarterHourChart points={showData.quarter_hours} />}
            {houseReport && <HouseShowReportPanel report={houseReport} />}
          </div>
        )}

        {showData?.is_completed && !watchWorldId && federationId && showData.federation_id === federationId && showId && (
          <PostMatchInterviewPanel showId={showId} />
        )}
      </div>
      {canEditBooth && federationId && (
        <CommentaryBoothModal
          federationId={federationId}
          open={boothModalOpen}
          onClose={() => setBoothModalOpen(false)}
          onSaved={team => setBoothSavedNotice(
            `Commentary booth updated: ${team.pbp.name} and ${team.color.name}. Subsequent shows will use this booth.`,
          )}
        />
      )}
    </div>
  );
}
