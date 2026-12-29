import { useEffect, useState } from 'react';
import { api, type Couples } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-0.5 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const field = 'rounded border border-gray-700 bg-surface px-2 py-1 text-xs text-gray-200';

/** Couples on television: who's together, who's come between them and how it ends. */
export default function CouplesPanel({ federationId, dayKey, onStarted }: { federationId: string; dayKey?: string | null; onStarted?: () => void }) {
  const [data, setData] = useState<Couples | null>(null);
  const [one, setOne] = useState('');
  const [two, setTwo] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getCouples(federationId, controller.signal)
      .then(found => { if (!controller.signal.aborted && Array.isArray(found?.couples)) setData(found); })
      .catch(() => { /* the page is fine without it */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!data || (data.couples.length === 0 && data.free.length < 2)) return null;
  const act = async (fn: () => Promise<Couples>) => {
    setBusy(true);
    setError('');
    try {
      setData(await fn());
      setOne('');
      setTwo('');
      onStarted?.();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="couples" className="space-y-3 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h3 id="couples" className="font-medium text-white">On-screen couples</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {data.couples.map(c => (
        <div key={c.a.id} className="space-y-1 rounded border border-gray-800 p-2">
          <p className="text-white">{c.a.name} and {c.b.name}</p>
          <p className="text-xs text-gray-400">{c.weeks === 0 ? 'New this week.' : `${c.weeks} ${c.weeks === 1 ? 'week' : 'weeks'} on television.`} {c.word}</p>
          {c.rival && (
            <p className="flex flex-wrap items-center gap-2 text-amber-300">
              {c.rival.name} has eyes for {c.b.name}.
              <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.answerRival(federationId, c.a.id, true))}>Make a feud of it</button>
              <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.answerRival(federationId, c.a.id, false))}>Leave it out</button>
            </p>
          )}
          <div className="flex flex-wrap gap-2">
            {[[c.a, c.b], [c.b, c.a]].map(([who, other]) => (
              <button key={who.id} type="button" className={button} disabled={busy}
                onClick={() => void act(() => api.splitCouple(federationId, who.id, true))}>{who.name} turns on {other.name}</button>
            ))}
            <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.splitCouple(federationId, c.a.id, false))}>Part as friends</button>
          </div>
        </div>
      ))}
      {data.free.length >= 2 && (
        <>
          <p className="text-xs text-gray-400">A couple gets a pop, and a little more in every week they're both on a show, for about two months.</p>
          <div className="flex flex-wrap gap-2">
            {([[one, setOne, 'First of the couple', two], [two, setTwo, 'Second of the couple', one]] as const).map(([value, set, label, other]) => (
              <select key={label} aria-label={label} className={field} value={value} onChange={e => set(e.target.value)}>
                <option value="">Pick someone</option>
                {data.free.filter(w => w.id !== other).map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
              </select>
            ))}
            <button type="button" className={button} disabled={busy || !one || !two} onClick={() => void act(() => api.pairCouple(federationId, one, two))}>Put them together</button>
          </div>
        </>
      )}
    </section>
  );
}
