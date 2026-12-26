import { useEffect, useState } from 'react';
import { api, type NameRights } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const field = 'rounded border border-gray-700 bg-surface px-2 py-1 text-xs text-gray-200';
const money = (n: number) => `$${n.toLocaleString()}`;

/** Who owns the names on your roster: buy them, sell them, or start somebody again under a new one. */
export default function NameRightsPanel({ federationId, dayKey, onDone }: { federationId: string; dayKey?: string | null; onDone?: () => void }) {
  const [view, setView] = useState<NameRights | null>(null);
  const [pick, setPick] = useState('');
  const [names, setNames] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getNameRights(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && Array.isArray(data?.owned)) setView(data); })
      .catch(() => { /* the roster is fine without it */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view || view.owned.length + view.buyable.length + view.settle.length === 0) return null;
  const act = async (fn: () => Promise<NameRights>) => {
    setBusy(true);
    setError('');
    try {
      setView(await fn());
      setPick('');
      onDone?.();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="name-rights" className="space-y-2 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h3 id="name-rights" className="font-medium text-white">Name rights</h3>
      <p className="text-xs text-gray-400">
        A name you own stays with you. Someone who leaves has {view.days} days to have it bought, or they start again under a new one and lose part of their following.
      </p>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {view.settle.map(s => (
        <div key={s.wrestler_id} className="space-y-1 rounded border border-amber-700 p-2">
          <p>{s.owner} owns the name {s.name}.{s.until ? ` Settle it by ${s.until}.` : ''}{s.for_sale ? '' : " They won't sell it."}</p>
          <div className="flex flex-wrap gap-2">
            {s.for_sale && (
              <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.buyName(federationId, s.wrestler_id))}>
                Buy it for {money(s.price)}
              </button>
            )}
            <input aria-label={`New name for ${s.name}`} placeholder="New name, or leave it empty" maxLength={60} className={`${field} flex-1`}
              value={names[s.wrestler_id] ?? ''} onChange={e => setNames({ ...names, [s.wrestler_id]: e.target.value })} />
            <button type="button" className={button} disabled={busy}
              onClick={() => void act(() => api.newRingName(federationId, s.wrestler_id, names[s.wrestler_id]?.trim() || null))}>Start again</button>
          </div>
        </div>
      ))}
      {view.owned.length > 0 && (
        <ul className="space-y-1">
          {view.owned.map(o => (
            <li key={o.wrestler_id} className="flex flex-wrap items-center justify-between gap-2">
              <span>{o.name}{o.works_for && <span className="text-xs text-gray-400"> works for {o.works_for}</span>}</span>
              <label className="flex items-center gap-1 text-xs text-gray-400">
                <input type="checkbox" checked={o.for_sale} disabled={busy}
                  onChange={e => { const sell = e.target.checked; void act(() => api.setNameForSale(federationId, o.wrestler_id, sell)); }} />
                Sell it for {money(o.price)} if they leave
              </label>
            </li>
          ))}
        </ul>
      )}
      {view.buyable.length > 0 && (
        <div className="flex flex-wrap gap-2">
          <select aria-label="A name to buy" value={pick} onChange={e => setPick(e.target.value)} className={field}>
            <option value="">Buy the rights to a name</option>
            {view.buyable.map(b => <option key={b.wrestler_id} value={b.wrestler_id}>{b.name}, {money(b.price)}</option>)}
          </select>
          <button type="button" className={button} disabled={busy || !pick} onClick={() => void act(() => api.buyName(federationId, pick))}>Buy it</button>
        </div>
      )}
    </section>
  );
}
