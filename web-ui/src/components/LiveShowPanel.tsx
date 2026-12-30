import { useCallback, useEffect, useState } from 'react';
import { api, type LiveAudible, type LiveReaction, type LiveSegment, type LiveShow, type LiveTonight, type LiveTrouble } from '../api/client';
import { formatDollars } from '../utils/currency';
import { useRealtimeOptional } from '../context/RealtimeContext';
import LiveActivityStrip from './LiveActivityStrip';
import { getErrorMessage } from '../utils/errors';
import { CrowdReactionBadge, MatchStoryNotes, PostShowStorytelling, SegmentChantMeter } from './ShowStorytelling';

interface LiveShowPanelProps {
  worldId: string;
  /** Changes when the day moves on, so tonight's shows are read again. */
  dayKey?: string | null;
}

const REACTION_LABELS: Record<LiveReaction, string> = { cheer: 'Cheer', boo: 'Boo', fire: 'Fire', sleep: 'Snooze' };

function isTonight(data: unknown): data is { shows: LiveTonight[] } {
  return !!data && typeof data === 'object' && Array.isArray((data as { shows?: unknown }).shows);
}

function crowdWord(crowd: number | null): string {
  if (crowd === null) return '';
  if (crowd >= 70) return 'Red hot';
  if (crowd >= 55) return 'Warm';
  if (crowd >= 40) return 'Steady';
  return 'Cold';
}

const SIMPLE_CALLS = [
  ['cut_short', 'Keep it short'], ['go_long', 'Give them more time'], ['send_doctor', 'Send the doctor to ringside'],
] as const;
const call = 'px-2 py-1 rounded text-xs border border-gray-700 text-gray-200 hover:border-gray-500 disabled:opacity-50';

function AudibleControls({ show, next, busy, onCall }: {
  show: LiveShow;
  next: LiveSegment;
  busy: boolean;
  onCall: (audible: LiveAudible) => void;
}) {
  const [helper, setHelper] = useState('');
  const [speaker, setSpeaker] = useState('');
  const entrants = next.entrants ?? [];
  const bench = show.bench ?? [];
  const matchCalls = show.next_is_match && !show.next_called;
  const called = next.audible ? <p className="text-xs text-amber-300">Audible called: {next.audible}</p> : null;
  if (show.audibles_left <= 0) return called ?? <p className="text-xs text-gray-500">No audibles left tonight.</p>;
  return (
    <div className="space-y-2 border-t border-gray-800 pt-2">
      {called}
      <p className="text-xs text-gray-400">Call an audible ({show.audibles_left} left tonight):</p>
      <div className="flex flex-wrap items-center gap-2">
        {show.can_swap && (
          <button type="button" disabled={busy} onClick={() => onCall({ kind: 'swap_next' })} className={call}>
            Run the one after next first
          </button>
        )}
        <label htmlFor="live-speaker" className="text-xs text-gray-400">Cut to a promo:</label>
        <select id="live-speaker" value={speaker} onChange={e => setSpeaker(e.target.value)}
          className="bg-surface border border-gray-700 rounded text-xs text-gray-200 px-1 py-0.5">
          <option value="">Pick who talks</option>
          {[...entrants, ...bench].map(b => <option key={b.wrestler_id} value={b.wrestler_id}>{b.name}</option>)}
        </select>
        {speaker && (
          <button type="button" disabled={busy} onClick={() => onCall({ kind: 'cut_to_promo', wrestler_id: speaker })} className={call}>
            Hand over the microphone
          </button>
        )}
      </div>
      {matchCalls && <div className="flex flex-wrap gap-2">
        {SIMPLE_CALLS.map(([kind, label]) => (
          <button key={kind} type="button" disabled={busy} onClick={() => onCall({ kind })} className={call}>{label}</button>
        ))}
        {entrants.map(e => (
          <button key={e.wrestler_id} type="button" disabled={busy}
            onClick={() => onCall({ kind: 'change_finish', wrestler_id: e.wrestler_id })}
            className="px-2 py-1 rounded text-xs border border-gray-700 text-gray-200 hover:border-gray-500 disabled:opacity-50">
            {e.name} goes over
          </button>
        ))}
      </div>}
      {matchCalls && bench.length > 0 && entrants.length > 0 && (
        <div className="flex flex-wrap items-center gap-2">
          <label htmlFor="live-run-in" className="text-xs text-gray-400">Run-in ({formatDollars(show.run_in_fee)}):</label>
          <select id="live-run-in" value={helper} onChange={e => setHelper(e.target.value)}
            className="bg-surface border border-gray-700 rounded text-xs text-gray-200 px-1 py-0.5">
            <option value="">Pick a wrestler</option>
            {bench.map(b => <option key={b.wrestler_id} value={b.wrestler_id}>{b.name}</option>)}
          </select>
          {helper && entrants.map(e => (
            <button key={e.wrestler_id} type="button" disabled={busy}
              onClick={() => onCall({ kind: 'run_in', wrestler_id: helper, for_wrestler_id: e.wrestler_id })}
              className="px-2 py-1 rounded text-xs border border-gray-700 text-gray-200 hover:border-gray-500 disabled:opacity-50">
              Helps {e.name}
            </button>
          ))}
        </div>
      )}
      <p className="text-[11px] text-gray-500">
        Keeping it short holds the rating between 2 and 3.5 stars. More time makes a good match better and a poor one
        worse, and tires them out. With the doctor there nobody gets injured. Changing the finish costs the planned winner{' '}
        {show.change_finish_morale} morale.
      </p>
    </div>
  );
}

function Trouble({ trouble, yours, busy, onAnswer }: {
  trouble: LiveTrouble; yours: boolean; busy: boolean; onAnswer: (choice: string) => void;
}) {
  if (trouble.answer) return <p className="text-xs text-gray-400">{trouble.line} {trouble.result}</p>;
  return (
    <div role="alert" className="space-y-2 rounded border border-red-700 p-2">
      <p className="text-sm text-red-200">{trouble.line}</p>
      {!yours && <p className="text-xs text-gray-400">The promoter is deciding what to do.</p>}
      {yours && trouble.options.map(o => (
        <button key={o.key} type="button" disabled={busy} onClick={() => onAnswer(o.key)}
          className="block w-full rounded border border-gray-700 px-2 py-1 text-left text-xs text-gray-200 hover:border-gray-500 disabled:opacity-50">
          {o.label}<span className="block text-gray-400">{o.detail}</span>
        </button>
      ))}
    </div>
  );
}

/** Tonight's show, one segment at a time: run it, call audibles, and react with everyone watching. */
export default function LiveShowPanel({ worldId, dayKey }: LiveShowPanelProps) {
  const realtime = useRealtimeOptional();
  const [localTonight, setLocalTonight] = useState<LiveTonight[] | null>(null);
  const [showId, setShowId] = useState<string | null>(null);
  const [localShow, setLocalShow] = useState<LiveShow | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const syncNonce = realtime?.syncNonceByWorld[worldId] ?? 0;
  const setLiveTonightForWorld = realtime?.setLiveTonightForWorld;
  const setLiveShowForWorld = realtime?.setLiveShowForWorld;
  const registerWorldTarget = realtime?.registerWorldTarget;

  useEffect(() => {
    if (!registerWorldTarget) return;
    return registerWorldTarget(worldId);
  }, [registerWorldTarget, worldId]);

  const tonight = realtime && realtime.liveTonightByWorld[worldId] !== undefined
    ? realtime.liveTonightByWorld[worldId]
    : localTonight;
  const show = showId
    ? (realtime?.liveShowsByWorld[worldId]?.[showId] ?? localShow)
    : null;

  useEffect(() => {
    const controller = new AbortController();
    api.getLiveTonight(worldId, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        const shows = isTonight(data) ? data.shows : null;
        setLocalTonight(shows);
        if (shows && setLiveTonightForWorld) setLiveTonightForWorld(worldId, shows);
      })
      .catch(() => {
        if (!controller.signal.aborted) setLocalTonight(null);
      });
    return () => controller.abort();
  }, [worldId, dayKey, syncNonce, setLiveTonightForWorld]);

  const load = useCallback((signal?: AbortSignal) => {
    if (!showId) return Promise.resolve();
    return api.getLiveShow(worldId, showId, signal)
      .then(data => {
        if (!signal?.aborted && data && Array.isArray(data.segments)) {
          setLocalShow(data);
          setLiveShowForWorld?.(worldId, data);
        }
      })
      .catch(err => {
        if (!signal?.aborted) setError(getErrorMessage(err));
      });
  }, [worldId, showId, setLiveShowForWorld]);

  // Initial load on show selection / day change, and snapshot recovery only on sequence gap or reconnect.
  useEffect(() => {
    if (!showId) {
      setLocalShow(null);
      return;
    }
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [showId, load, dayKey, syncNonce]);

  if (!tonight || tonight.length === 0) return null;

  const act = async (fn: () => Promise<LiveShow>) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const updated = await fn();
      setLocalShow(updated);
      setLiveShowForWorld?.(worldId, updated);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const needsAnswer = !!show?.trouble && !show.trouble.answer;
  const next = show?.segments.find(s => s.status === 'next') ?? null;
  const activeShowName = show?.status === 'live'
    ? show.name
    : (tonight.find(t => t.status === 'live')?.name ?? null);

  return (
    <section className="bg-inset border border-gray-800 rounded-lg p-4 space-y-3" aria-labelledby="live-title">
      <LiveActivityStrip worldId={worldId} activeShowName={activeShowName} />
      <h3 id="live-title" className="text-sm font-bold text-gray-200">Show night</h3>
      <ul className="flex flex-wrap gap-2" aria-label="Tonight's shows">
        {tonight.map(t => (
          <li key={t.show_id}>
            <button type="button" aria-pressed={showId === t.show_id}
              onClick={() => setShowId(showId === t.show_id ? null : t.show_id)}
              className={`px-2 py-1 rounded text-xs border ${showId === t.show_id
                ? 'border-amber-500 text-amber-300' : 'border-gray-700 text-gray-300 hover:border-gray-500'}`}>
              {t.status === 'live' ? 'LIVE · ' : ''}{t.name}
            </button>
          </li>
        ))}
      </ul>

      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {show && (
        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="text-gray-400">
              {show.status === 'not_started' && 'Ready when you are.'}
              {show.status === 'live' && `Live. Crowd: ${crowdWord(show.crowd)}`}
              {show.status === 'finished' && `Final: ${show.overall_rating ?? '?'} stars, ${show.attendance?.toLocaleString() ?? '?'} fans`}
              {show.status === 'canceled' && 'Called off.'}
            </span>
            {show.you_run_it && show.status === 'not_started' && (
              <button type="button" disabled={busy}
                onClick={() => act(() => api.goLive(worldId, show.show_id))}
                className="px-3 py-1 rounded bg-red-700 hover:bg-red-600 text-white text-xs font-semibold disabled:opacity-50">
                Go live
              </button>
            )}
            {show.you_run_it && show.status === 'live' && (
              <button type="button" disabled={busy || needsAnswer}
                onClick={() => act(() => api.runNextSegment(worldId, show.show_id))}
                className="px-3 py-1 rounded bg-accent hover:bg-accent/90 text-white text-xs font-semibold disabled:opacity-50">
                {next ? 'Run next segment' : 'Close the show'}
              </button>
            )}
          </div>

          {show.trouble && show.status === 'live' && (
            <Trouble trouble={show.trouble} yours={show.you_run_it} busy={busy}
              onAnswer={choice => act(() => api.answerTrouble(worldId, show.show_id, choice))} />
          )}

          <ol className="space-y-2">
            {show.segments.map(seg => {
              const liveDelta = realtime?.liveReactionDeltas[`${show.show_id}:${seg.segment_id}`] ?? 0;
              return (
                <li key={seg.segment_id} className={`border rounded p-2 ${seg.status === 'next'
                  ? 'border-amber-600' : 'border-gray-800'} `}>
                  <div className="flex justify-between gap-2 text-xs">
                    <span className={seg.status === 'waiting' ? 'text-gray-500' : 'text-gray-200'}>{seg.title}</span>
                    {seg.status === "done" && <CrowdReactionBadge reaction={seg.crowd_reaction ?? seg.crowd} />}
                    {seg.rating !== null && <span className="text-amber-300">{seg.rating.toFixed(1)}★</span>}
                  </div>
                  {seg.audible && <p className="text-[11px] text-amber-400">{seg.audible}</p>}
                  {seg.status === "done" && <><MatchStoryNotes story={seg.story} order={seg.order} compact /><SegmentChantMeter chant={seg.chant} /></>}
                  {seg.status === 'done' && seg.winner && (
                    <p className="text-xs text-gray-300">{seg.winner} wins.{seg.finish ? ` ${seg.finish}` : ''}</p>
                  )}
                  {seg.status === 'done' && seg.highlights && seg.highlights.length > 0 && (
                    <ul className="text-[11px] text-gray-400 list-disc ml-4">
                      {seg.highlights.map((h, i) => <li key={i}>{h}</li>)}
                    </ul>
                  )}
                  {seg.status === 'done' && (
                    <div className="flex flex-wrap items-center justify-between gap-2 mt-1">
                      <div className="flex flex-wrap gap-1" aria-label="Reactions">
                        {show.reactions.map(r => (
                          <button key={r} type="button" disabled={busy} aria-pressed={seg.your_reaction === r}
                            onClick={() => act(() => api.reactToSegment(worldId, show.show_id, seg.segment_id, r))}
                            className={`px-1.5 py-0.5 rounded text-[11px] border ${seg.your_reaction === r
                              ? 'border-amber-500 bg-amber-600/20 text-amber-200' : 'border-gray-700 text-gray-400'}`}>
                            {REACTION_LABELS[r]} {seg.reactions[r] ?? 0}
                          </button>
                        ))}
                      </div>
                      {liveDelta > 0 && (
                        <span className="text-[11px] font-semibold text-green-400 tabular-nums" data-testid={`live-delta-${seg.segment_id}`}>
                          +{liveDelta} live
                        </span>
                      )}
                    </div>
                  )}
                </li>
              );
            })}
          </ol>

          {show.status === 'finished' && (
            <PostShowStorytelling
              quarterHours={show.quarter_hours}
              houseReport={show.house_report}
              compact
            />
          )}

          {show.you_run_it && show.status === 'live' && next && !needsAnswer && (
            <AudibleControls show={show} next={next} busy={busy}
              onCall={audible => act(() => api.callAudible(worldId, show.show_id, audible))} />
          )}
        </div>
      )}
    </section>
  );
}
