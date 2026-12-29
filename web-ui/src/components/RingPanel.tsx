import { useEffect, useState } from 'react';
import { api, type Rings } from '../api/client';
import { getErrorMessage } from '../utils/errors';

/** Choose the ring the promotion wrestles in, with who it helps and who it hurts. */
export default function RingPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [data, setData] = useState<Rings | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getRings(federationId, controller.signal)
      .then(found => { if (!controller.signal.aborted && Array.isArray(found?.rings)) setData(found); })
      .catch(() => { /* the standard ring needs no panel */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!data) return null;
  const choose = async (id: string) => {
    setBusy(true);
    setError('');
    try {
      setData(await api.chooseRing(federationId, id));
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  return (
    <section aria-labelledby="ring-choice" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <h3 id="ring-choice" className="font-medium text-white">Your ring</h3>
      <p className="text-xs text-gray-400">
        A new ring costs ${data.cost.toLocaleString()} and works on everybody in it, visitors too.
        {data.again ? ` You can change it from ${data.again}.` : ' You can change it once every three months.'}
      </p>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      <ul className="space-y-2">
        {data.rings.map(r => (
          <li key={r.id} className={`rounded bg-surface p-3 ${r.id === data.ring ? 'border border-amber-700' : ''}`}>
            <div className="flex items-center justify-between gap-2">
              <p className="text-gray-200">{r.label}</p>
              {r.id === data.ring ? <span className="text-xs text-amber-300">In use</span> : (
                <button type="button" disabled={busy || data.again !== null} onClick={() => void choose(r.id)} aria-label={`Switch to the ${r.label.toLowerCase()}`}
                  className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40">Switch</button>
              )}
            </div>
            <p className="text-xs text-gray-400">{r.about}</p>
            {(r.better_for > 0 || r.worse_for > 0) && (
              <p className="text-xs text-gray-500">
                Better for {r.better_for} of your {data.roster}{r.helps.length > 0 && `, most of all ${r.helps.join(', ')}`}. Worse for {r.worse_for}{r.hurts.length > 0 && `, most of all ${r.hurts.join(', ')}`}.
              </p>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
