import { useEffect, useRef, useState } from 'react';
import { api, type BookerCareer } from '../api/client';
import { useGame } from '../context/GameContext';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const money = (n: number) => `$${n.toLocaleString('en-US')}`;
const WHY: Record<string, string> = { sacked: 'sacked', resigned: 'resigned', left: 'left for a better job', closed: 'it closed' };

interface Props {
  worldId: string;
  dayKey?: string | null;
  /** Off a page that has room for it, it only watches for a job change. */
  hidden?: boolean;
  onCareer?: (career: BookerCareer | null) => void;
}

/** Your career when you're hired rather than an owner: the job, the owner's patience, offers and openings. */
export default function BookerPanel({ worldId, dayKey, hidden, onCareer }: Props) {
  const { federationId, setGame } = useGame();
  const [career, setCareer] = useState<BookerCareer | null>(null);
  const [busy, setBusy] = useState(false);
  const [leaving, setLeaving] = useState(false);
  const [error, setError] = useState('');
  const latest = useRef({ federationId, setGame, onCareer });
  useEffect(() => { latest.current = { federationId, setGame, onCareer }; });

  const show = async (next: BookerCareer | null) => {
    setCareer(next);
    latest.current.onCareer?.(next);
    // The page you're on follows the job.
    if (next && (next.job?.federation_id ?? null) !== latest.current.federationId) {
      latest.current.setGame(worldId, await api.getMyPlayer(worldId));
    }
  };

  useEffect(() => {
    const controller = new AbortController();
    api.getBooker(worldId, controller.signal)
      .then(d => { if (!controller.signal.aborted && d && 'career' in d) return show(d.career); })
      .catch(() => { /* the page is fine without it */ });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [worldId, dayKey]);

  if (!career || hidden) return null;
  const act = async (fn: () => Promise<{ career: BookerCareer | null }>) => {
    setBusy(true);
    setError('');
    try {
      await show((await fn()).career);
      setLeaving(false);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const { job, offers, openings, past } = career;
  const applied = openings.filter(o => o.applied).length;

  return (
    <section aria-labelledby="booker-career" className="mb-4 space-y-3 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h2 id="booker-career" className="heading-display font-medium text-white">{job ? `Booker at ${job.promotion}` : 'Between jobs'}</h2>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {job && <p>The owner is {job.owner}. Confidence {job.confidence} of 100. {money(job.wage)} a week.</p>}
      <p className="text-xs text-gray-400">Your name in the business: {career.name} of 100. Earned so far: {money(career.purse)}.</p>

      {offers.map(o => (
        <p key={o.federation_id} className="flex flex-wrap items-center gap-2">
          <span>{o.promotion} (prestige {o.prestige}) offers {money(o.wage)} a week, until {o.until}.</span>
          <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.acceptBookerJob(worldId, o.federation_id))}>Take the job at {o.promotion}</button>
        </p>
      ))}

      {!job && openings.length > 0 && (
        <>
          <p className="text-xs text-gray-400">Apply to up to {career.most}. They answer on Monday, and someone gets readier to take a chance each week you wait.</p>
          <ul className="space-y-1">
            {openings.map(o => (
              <li key={o.federation_id} className="flex flex-wrap items-center gap-2">
                <span className="min-w-48 flex-1">{o.promotion}<span className="text-xs text-gray-400"> prestige {o.prestige}, {money(o.wage)} a week</span></span>
                {o.barred ? <span className="text-xs text-gray-400">Won't have you back yet</span>
                  : o.applied ? <span className="text-xs text-gray-400">Applied</span>
                    : <button type="button" className={button} disabled={busy || applied >= career.most} aria-label={`Apply to ${o.promotion}`}
                        onClick={() => void act(() => api.applyBookerJob(worldId, o.federation_id))}>Apply</button>}
              </li>
            ))}
          </ul>
        </>
      )}

      {job && (leaving
        ? (
          <p className="flex flex-wrap items-center gap-2">
            <span>Leave {job.promotion}? Everything you built stays there.</span>
            <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.resignBookerJob(worldId))}>Yes, resign</button>
            <button type="button" className={button} onClick={() => setLeaving(false)}>Stay</button>
          </p>
        )
        : <button type="button" className={button} onClick={() => setLeaving(true)}>Resign</button>)}

      {past.length > 0 && (
        <details>
          <summary className="cursor-pointer text-xs text-gray-400">Jobs so far</summary>
          <ul className="mt-1 text-xs">{past.map(p => <li key={`${p.fed}-${p.from}`}>{p.name}, {p.from} to {p.to}: {WHY[p.why] ?? p.why}.</li>)}</ul>
        </details>
      )}
    </section>
  );
}
