import { useEffect, useState } from 'react';
import { api, type Festival } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-0.5 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';

/** Festival week: shows from four weeks before it starts, and all through it. */
export default function FestivalPanel({ federationId, dayKey, roster }: {
  federationId: string; dayKey?: string | null; roster: { id: string; name: string }[];
}) {
  const [data, setData] = useState<Festival | null>(null);
  const [seats, setSeats] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getFestival(federationId, controller.signal)
      .then(found => { if (!controller.signal.aborted && Array.isArray(found?.town)) setData(found); })
      .catch(() => { /* the page is fine without it */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!data || (!data.soon && data.past.length === 0)) return null;
  const act = async (fn: () => Promise<Festival>) => {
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
  const last = data.past[0];

  return (
    <section aria-labelledby="festival" className="space-y-2 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h3 id="festival" className="font-medium text-white">Festival week</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      <p className="text-xs text-gray-400">
        {data.from} to {data.to}, {data.region}. Fans travel for it, and every promotion in town splits them.
      </p>
      {data.soon && (
        <>
          {data.shows.map(s => (
            <div key={s.id} className="flex flex-wrap items-center gap-2">
              <span className="flex-1">{s.name}, {s.date}{s.there && ', at the festival'}</span>
              {s.can_move && (
                <button type="button" className={button} disabled={busy} aria-label={`Take ${s.name} to the festival`}
                  onClick={() => void act(() => api.moveToFestival(federationId, s.id))}>Take it there</button>
              )}
            </div>
          ))}
          {data.shows.length === 0 && <p className="text-xs text-gray-400">You have no television booked that week yet.</p>}
          {data.booth.taken && <p className="text-xs">You have a booth. Your wrestlers are signing autographs.</p>}
          {!data.booth.taken && data.booth.open && (
            <details>
              <summary className="cursor-pointer text-xs text-gray-400">Take a booth for ${data.booth.cost.toLocaleString()}: a bigger share, and up to {data.booth.seats} wrestlers meet the fans</summary>
              <div className="my-2 flex flex-wrap gap-2">
                {roster.map(w => (
                  <label key={w.id} className="flex items-center gap-1 text-xs">
                    <input type="checkbox" checked={seats.includes(w.id)} disabled={!seats.includes(w.id) && seats.length >= data.booth.seats}
                      onChange={e => setSeats(e.target.checked ? [...seats, w.id] : seats.filter(x => x !== w.id))} />
                    {w.name}
                  </label>
                ))}
              </div>
              <button type="button" className={button} disabled={busy || seats.length === 0} onClick={() => void act(() => api.takeBooth(federationId, seats))}>Take the booth</button>
            </details>
          )}
          {data.town.length > 0 && (
            <ul className="space-y-1" aria-label="In town">
              {data.town.map(t => (
                <li key={t.promotion} className={`flex justify-between gap-2 text-xs ${t.yours ? 'text-amber-300' : ''}`}>
                  <span>{t.promotion}{t.booth && ', with a booth'}</span>
                  <span>{t.share}% of the crowd{t.fans > 0 && `, ${t.fans.toLocaleString()} fans so far`}{t.best !== null && `, best show ${t.best.toFixed(1)}★`}</span>
                </li>
              ))}
            </ul>
          )}
        </>
      )}
      {last && <p className="text-xs text-gray-400">{last.year}: {last.show} by {last.promotion} was the show of the festival, at {last.rating.toFixed(1)} stars.</p>}
    </section>
  );
}
