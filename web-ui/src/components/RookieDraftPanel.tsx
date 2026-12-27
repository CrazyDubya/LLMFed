import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type RookieDraft } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-0.5 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';

/** The league's rookie class: read the reports, put them in your order, and the draft does the rest. */
export default function RookieDraftPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [draft, setDraft] = useState<RookieDraft | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getRookieDraft(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.class)) setDraft(data); })
      .catch(() => { /* no league here */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!draft || (draft.class.length === 0 && !draft.last)) return null;

  const move = async (from: number, to: number) => {
    const ids = draft.class.map(r => r.id);
    ids.splice(to, 0, ...ids.splice(from, 1));
    setBusy(true);
    setError('');
    try {
      setDraft(await api.rankRookies(federationId, ids));
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="rookie-draft" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <h3 id="rookie-draft" className="font-medium text-white">Rookie draft</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {draft.class.length > 0 && (
        <>
          <p className="text-xs text-gray-400">
            {draft.rounds} rounds on {draft.night}. The order: {draft.order.join(', ')}. Put your favorites at the top and
            you get the highest one still there. Each signs for {draft.years} years at ${draft.salary} a week.
          </p>
          <ol className="space-y-1">
            {draft.class.map((r, i) => (
              <li key={r.id} className="flex flex-wrap items-center gap-2 rounded bg-surface p-2">
                <span className="w-5 text-right text-xs text-gray-500">{i + 1}</span>
                <span className="flex-1 min-w-40">
                  <Link to={`/wrestlers/${r.id}`} className="text-gray-200 hover:underline">{r.name}</Link>
                  <span className="block text-xs text-gray-400">{r.age}, {r.style}, {r.low} to {r.high} in the ring, {r.talks} on the mic</span>
                </span>
                {draft.in_it && (
                  <span className="flex gap-1">
                    <button type="button" className={button} disabled={busy || i === 0} onClick={() => void move(i, i - 1)} aria-label={`Move ${r.name} up`}>Up</button>
                    <button type="button" className={button} disabled={busy || i === 0} onClick={() => void move(i, 0)} aria-label={`Put ${r.name} first`}>First</button>
                    <button type="button" className={button} disabled={busy || i === draft.class.length - 1} onClick={() => void move(i, i + 1)} aria-label={`Move ${r.name} down`}>Down</button>
                  </span>
                )}
              </li>
            ))}
          </ol>
        </>
      )}
      {draft.last && (
        <div className="text-xs text-gray-400">
          <p className="text-gray-300">The {draft.last.year} draft</p>
          <ol className="space-y-0.5">
            {draft.last.picks.map(p => <li key={p.pick}>{p.pick}. {p.federation}: {p.name ?? 'passed, no room'}</li>)}
          </ol>
        </div>
      )}
    </section>
  );
}
