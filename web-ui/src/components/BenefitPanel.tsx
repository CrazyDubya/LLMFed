import { useEffect, useState } from 'react';
import { api, type BenefitView } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';

/** Give a night's gate to somebody who's hurt, or to a cause. */
export default function BenefitPanel({ showId }: { showId: string }) {
  const [view, setView] = useState<BenefitView | null>(null);
  const [pick, setPick] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getBenefit(showId, controller.signal)
      .then(data => { if (!controller.signal.aborted && Array.isArray(data?.causes)) setView(data); })
      .catch(() => { /* an ordinary show */ });
    return () => controller.abort();
  }, [showId]);

  if (!view || (!view.benefit && !view.possible)) return null;
  const act = async (fn: () => Promise<BenefitView>) => {
    setBusy(true);
    setError('');
    try {
      setView(await fn());
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const [kind, id] = pick.split(':');
  return (
    <section aria-labelledby="benefit" className="mt-4 rounded-lg border border-gray-800 bg-panel p-4 space-y-2 text-sm text-gray-300">
      <h3 id="benefit" className="font-medium text-white">Benefit night</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {view.benefit ? (
        <>
          <p>{view.benefit.given !== null ? `This night raised $${view.benefit.given.toLocaleString()} for ${view.benefit.for}.` : `The gate goes to ${view.benefit.for}.`}</p>
          {view.benefit.given === null && (
            <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.dropBenefit(showId))}>Make it an ordinary show</button>
          )}
        </>
      ) : view.wait_until ? <p className="text-xs text-gray-400">You can run a benefit every three months. The next can be from {view.wait_until}.</p> : (
        <>
          <p className="text-xs text-gray-400">Give the whole gate away. You lose the money, and your roster and your fans remember it.</p>
          <div className="flex flex-wrap gap-2">
            <select aria-label="Who it's for" value={pick} onChange={e => setPick(e.target.value)}
              className="rounded border border-gray-700 bg-surface p-1 text-xs text-gray-200">
              <option value="">Who is it for?</option>
              {view.hurt.map(w => <option key={w.id} value={`wrestler:${w.id}`}>{w.name}, who's out hurt</option>)}
              {view.causes.map(c => <option key={c.id} value={`cause:${c.id}`}>{c.label}</option>)}
            </select>
            <button type="button" className={button} disabled={busy || !pick}
              onClick={() => void act(() => api.planBenefit(showId, kind === 'wrestler' ? { wrestler_id: id } : { cause: id }))}>Give the gate away</button>
          </div>
        </>
      )}
    </section>
  );
}
