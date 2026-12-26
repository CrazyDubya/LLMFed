import { useEffect, useState } from 'react';
import { api, type SealedBids } from '../api/client';
import { formatDollars } from '../utils/currency';
import { getErrorMessage } from '../utils/errors';

type Lot = SealedBids['open'][number];
const input = 'w-24 rounded border border-gray-700 bg-surface px-2 py-1 text-xs text-gray-200';
const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-50';

function LotRow({ lot, weeks, busy, onBid, onBack }: {
  lot: Lot; weeks: SealedBids['weeks']; busy: boolean; onBid: (salary: number, weeks: number) => void; onBack: () => void;
}) {
  const [salary, setSalary] = useState(String(lot.yours?.salary ?? lot.worth));
  const [length, setLength] = useState(String(lot.yours?.weeks ?? weeks.usual));
  return (
    <li className="rounded bg-surface p-3 space-y-2">
      <p className="text-gray-200">{lot.name}{lot.popularity != null && `, popularity ${lot.popularity}`}</p>
      <p className="text-xs text-gray-400">
        Worth about {formatDollars(lot.worth)} a week. The envelopes open on {lot.night}.
        {lot.yours && <span className="text-amber-300"> Your bid is in: {formatDollars(lot.yours.salary)} for {lot.yours.weeks} weeks.</span>}
      </p>
      <form className="flex flex-wrap items-center gap-2 text-xs text-gray-400"
        onSubmit={e => { e.preventDefault(); onBid(Number(salary), Number(length)); }}>
        <label>A week $ <input type="number" min={100} step={50} value={salary} onChange={e => setSalary(e.target.value)} className={input} aria-label={`Weekly pay for ${lot.name}`} /></label>
        <label>Weeks <input type="number" min={weeks.min} max={weeks.max} value={length} onChange={e => setLength(e.target.value)} className={input} aria-label={`Weeks for ${lot.name}`} /></label>
        <button type="submit" className={button} disabled={busy}>{lot.yours ? 'Swap the envelope' : 'Seal the bid'}</button>
        {lot.yours && <button type="button" className={button} disabled={busy} onClick={onBack}>Take it back</button>}
      </form>
    </li>
  );
}

/** Stars on the block in a league: one secret bid each, settled in one night. */
export default function SealedBidsPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [view, setView] = useState<SealedBids | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getSealedBids(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.open)) setView(data); })
      .catch(() => { /* no league here */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  const act = async (fn: () => Promise<SealedBids>) => {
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

  if (!view || (view.open.length === 0 && view.past.length === 0)) return null;
  return (
    <section aria-labelledby="sealed-bids" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <h3 id="sealed-bids" className="font-medium text-white">Sealed-bid night</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {view.open.length > 0 && (
        <>
          <p className="text-xs text-gray-500">One secret bid each. Pay counts most, your prestige helps, and nobody hears what you offered.</p>
          <ul className="space-y-2">
            {view.open.map(lot => (
              <LotRow key={lot.wrestler_id} lot={lot} weeks={view.weeks} busy={busy}
                onBid={(salary, weeks) => void act(() => api.handInBid(federationId, lot.wrestler_id, salary, weeks))}
                onBack={() => void act(() => api.takeBidBack(federationId, lot.wrestler_id))} />
            ))}
          </ul>
        </>
      )}
      {view.past.length > 0 && (
        <ul className="space-y-0.5 text-xs text-gray-400">
          {view.past.map(p => (
            <li key={`${p.wrestler_id}-${p.date}`}>{p.date}: {p.winner ? `${p.name} to ${p.winner}, from ${p.bids} ${p.bids === 1 ? 'bid' : 'bids'}` : `nobody got close to ${p.name}`}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
