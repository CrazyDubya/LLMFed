import { useEffect, useState } from 'react';
import { api, type AdvanceJob, type SeasonChapter, type SeasonSkip, type SeasonSkips } from '../api/client';
import type { WorldEvent } from '../hooks/useWorldSocket';
import { getErrorMessage } from '../utils/errors';

interface SeasonSkipPanelProps {
  worldId: string;
  /** Changes when the day moves on, so progress is read again. */
  dayKey?: string | null;
  /** The world's live feed, newest first. Progress arrives as `advance` messages. */
  events?: WorldEvent[];
}

const field = 'max-w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-sm text-gray-100';
const button = 'rounded border border-gray-700 px-3 py-1 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';
const seasons = (n: number) => (n === 1 ? '1 season' : `${n} seasons`);
const dollars = (n: number) => `${n < 0 ? '-' : ''}$${Math.abs(Math.round(n)).toLocaleString('en-US')}`;
const stars = (n: number | null) => (n == null ? 'no rating' : `${n.toFixed(1)} stars`);

function Chapter({ chapter }: { chapter: SeasonChapter }) {
  const you = chapter.yours;
  return (
    <details className="border-t border-gray-800 pt-2">
      <summary className="cursor-pointer text-sm text-gray-100">
        {chapter.year}{you ? `: ${dollars(you.budget[0])} to ${dollars(you.budget[1])}, ${you.shows} shows averaging ${stars(you.average_rating)}` : ''}
      </summary>
      <div className="mt-2 grid gap-4 text-xs text-gray-300 md:grid-cols-2">
        {you && (
          <div className="space-y-2">
            <h5 className="font-semibold text-gray-200">Your franchise</h5>
            <p>
              Prestige {you.prestige[0]} to {you.prestige[1]}{you.plan ? `. The year's plan: ${you.plan.toLowerCase()}` : ''}.
              {you.best_show ? ` Best show: ${you.best_show.name}, ${stars(you.best_show.rating)}.` : ''}
              {you.biggest_feud ? ` Biggest feud: ${you.biggest_feud}.` : ''}
            </p>
            {you.joined.length > 0 && <p>Joined: {you.joined.join(', ')}.</p>}
            {you.left.length > 0 && <p>Left: {you.left.join(', ')}.</p>}
            {you.titles.length > 0 && <ul className="list-disc pl-4">{you.titles.map(t => <li key={t}>{t}</li>)}</ul>}
            {you.decisions.length > 0 && (
              <>
                <h6 className="text-gray-400">
                  The calls that shaped it{you.decisions_made > you.decisions.length ? `, of ${you.decisions_made}` : ''}
                </h6>
                <ul className="space-y-1">
                  {you.decisions.map((d, i) => (
                    <li key={`${d.date}-${i}`}>
                      <span className="text-gray-100">{d.headline}</span> {d.reason} {d.outcome && <span className="text-gray-400">{d.outcome}</span>}
                    </li>
                  ))}
                </ul>
              </>
            )}
          </div>
        )}
        <div className="space-y-2">
          <h5 className="font-semibold text-gray-200">Around the world</h5>
          {chapter.public.awards.length > 0 && <ul className="list-disc pl-4">{chapter.public.awards.map(a => <li key={a}>{a}</li>)}</ul>}
          <ol className="list-decimal pl-4" aria-label={`How the promotions stood at the end of ${chapter.year}`}>
            {chapter.public.promotions.map(p => (
              <li key={p.federation_id}>{p.name}: prestige {p.prestige}, {p.shows} shows, {stars(p.average_rating)}</li>
            ))}
          </ol>
          <ul aria-label={`Champions at the end of ${chapter.year}`}>
            {chapter.public.champions.map(c => <li key={c.title}>{c.title}: {c.holder ?? 'vacant'}</li>)}
          </ul>
        </div>
      </div>
    </details>
  );
}

/** Skip seasons and come back for a new one, with a chapter on each season that went by. */
export default function SeasonSkipPanel({ worldId, dayKey, events }: SeasonSkipPanelProps) {
  const [data, setData] = useState<SeasonSkips | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [count, setCount] = useState(1);
  const [play, setPlay] = useState(0);
  const [stops, setStops] = useState<string[]>([]);

  const latestAdvance = events?.find(ev => ev.type === 'advance')?.job as AdvanceJob | undefined;
  const liveJob = latestAdvance && latestAdvance.world_id === worldId ? latestAdvance : undefined;
  const liveDoneKey = liveJob && liveJob.status !== 'running' ? `${liveJob.id}:${liveJob.status}` : null;

  useEffect(() => {
    const controller = new AbortController();
    api.getSeasonSkips(worldId, controller.signal)
      .then(res => { if (!controller.signal.aborted && res && res.stops) { setData(res); setError(''); } })
      .catch(e => { if (!controller.signal.aborted) setError(getErrorMessage(e)); });
    return () => controller.abort();
  }, [worldId, dayKey, liveDoneKey]);

  if (!data) return error ? <p role="alert" className="text-sm text-red-400">{error}</p> : null;

  const act = async (fn: () => Promise<SeasonSkips>) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      setData(await fn());
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const answer = (skip: SeasonSkip, what: 'agree' | 'decline' | 'resume') => act(() => api.answerSeasonSkip(worldId, skip.id, what, stops));
  const toggle = (key: string) => setStops(stops.includes(key) ? stops.filter(s => s !== key) : [...stops, key]);
  const backIn = Number(data.today.slice(0, 4)) + count;
  const now = data.current;
  const last = data.last;
  const liveProgress = now?.status === 'running' && liveJob && liveJob.skip_id === now.id ? liveJob : undefined;
  const daysDone = liveProgress ? Math.max(now?.days_done ?? 0, liveProgress.days_done) : now?.days_done ?? 0;
  const daysTotal = liveProgress?.days_total || now?.days_total || 0;

  const stopList = (
    <fieldset className="space-y-1">
      <legend className="text-xs text-gray-400">Stop early if</legend>
      {Object.entries(data.stops).map(([key, label]) => (
        <label key={key} className="flex items-center gap-2 text-sm text-gray-200">
          <input type="checkbox" checked={stops.includes(key)} onChange={() => toggle(key)} /> {label}
        </label>
      ))}
    </fieldset>
  );

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="skip-heading">
      <h3 id="skip-heading" className="text-sm font-semibold text-amber-300">Skip ahead</h3>
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}

      {now?.status === 'running' && (
        <div className="space-y-2 text-sm text-gray-200">
          <p>
            {now.paused ? 'The skip was interrupted.' : 'The franchises are running themselves.'} Day {daysDone} of {daysTotal}, back on {now.until_date}.
          </p>
          <progress className="h-2 w-full" value={daysDone} max={daysTotal} aria-label="Skipping ahead" />
          {now.paused
            ? <button type="button" className={button} disabled={busy} onClick={() => answer(now, 'resume')}>Carry on</button>
            : <button type="button" className={button} disabled={busy}
              onClick={() => act(async () => { await api.stopAdvance(worldId); return api.getSeasonSkips(worldId); })}>Stop after today</button>}
        </div>
      )}

      {now?.status === 'proposed' && (
        <div className="space-y-3 text-sm text-gray-200">
          <p>
            {now.yours ? 'You proposed' : `${now.proposed_by} proposed`} skipping {seasons(now.seasons)} and coming back on {now.until_date}.
            {now.waiting_for.length > 0 && ` Waiting for ${now.waiting_for.join(', ')}.`}
          </p>
          {!now.you_agreed && stopList}
          <div className="flex gap-2">
            {!now.you_agreed && <button type="button" className={button} disabled={busy} onClick={() => answer(now, 'agree')}>Agree</button>}
            {now.you_agreed && now.waiting_for.length === 0 && (
              <button type="button" className={button} disabled={busy} onClick={() => answer(now, 'agree')}>Start it</button>
            )}
            <button type="button" className={button} disabled={busy} onClick={() => answer(now, 'decline')}>{now.yours ? 'Take it back' : 'Say no'}</button>
          </div>
        </div>
      )}

      {data.can_propose && (
        <div className="space-y-3">
          <p className="text-xs text-gray-400">
            Every franchise runs itself on its own guidance, day by day, until the season you come back for. A checkpoint is saved first.
            {data.shared ? ' Everyone who runs a promotion here has to agree.' : ''}
          </p>
          <div className="flex flex-wrap items-end gap-4 text-sm text-gray-200">
            <label className="block text-xs text-gray-400">
              Seasons to skip
              <input type="number" min={1} max={data.max_seasons} value={count} className={`${field} mt-1 block w-20`}
                onChange={e => setCount(Math.max(1, Math.min(data.max_seasons, Number(e.target.value) || 1)))} />
            </label>
            <label className="block text-xs text-gray-400">
              Then keep a rhythm
              <select value={play} className={`${field} mt-1 block`} onChange={e => setPlay(Number(e.target.value))}>
                <option value={0}>Just this once</option>
                {[1, 2, 3, 5].map(n => <option key={n} value={n}>Play {seasons(n)}, then propose it again</option>)}
              </select>
            </label>
          </div>
          {stopList}
          <button type="button" className={button} disabled={busy}
            onClick={() => act(() => api.proposeSeasonSkip(worldId, { seasons: count, stop_on: stops, play_between: play }))}>
            {data.shared ? `Propose coming back for ${backIn}` : `Skip to ${backIn}`}
          </button>
          {data.rhythm?.next && <p className="text-xs text-gray-400">Your rhythm: the next skip is proposed on {data.rhythm.next}.</p>}
        </div>
      )}

      {last && !now && (
        <div className="space-y-2" data-testid="catch-up">
          <h4 className="text-sm text-gray-100">While you were away: {last.from_date} to {last.chapters.at(-1)?.end ?? last.until_date}</h4>
          {last.stop_reason && <p className="text-sm text-amber-300">It stopped early. {last.stop_reason}{last.stop_detail ? ` ${last.stop_detail}` : ''}</p>}
          {last.chapters.map(c => <Chapter key={c.start} chapter={c} />)}
        </div>
      )}
    </section>
  );
}
