import { useEffect, useRef, useState } from 'react';
import { api, type RevoiceView } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const price = (usd: number) => usd <= 0 ? 'nothing' : usd < 0.01 ? 'under a cent' : `about $${usd.toFixed(2)}`;

/** Have the AI booth call a past show's matches properly, one at a time. */
export default function RevoicePanel({ showId, onChanged }: { showId: string; onChanged: () => void }) {
  const [view, setView] = useState<RevoiceView | null>(null);
  const [working, setWorking] = useState<string | null>(null);
  const [error, setError] = useState('');
  const stop = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    api.getRevoice(showId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.matches)) setView(data); })
      .catch(() => { /* not yours to re-voice */ });
    return () => { controller.abort(); stop.current = true; };
  }, [showId]);

  if (!view || (view.ready === 0 && !working)) return null;

  const start = async () => {
    stop.current = false;
    setError('');
    try {
      for (const match of view.matches.filter(m => m.state === 'ready')) {
        if (stop.current) break;
        setWorking(match.title);
        const next = await api.revoiceMatch(showId, match.match_id);
        setView(next);
        onChanged();
      }
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setWorking(null);
    }
  };

  return (
    <section aria-label="Re-voice this show" className="rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300 space-y-2">
      {working ? (
        <div className="flex flex-wrap items-center gap-3">
          <p role="status">The booth is calling {working}.</p>
          <button type="button" onClick={() => { stop.current = true; }}
            className="rounded border border-gray-700 px-3 py-1 text-xs text-gray-200 hover:border-gray-500">Stop after this one</button>
        </div>
      ) : (
        <div className="flex flex-wrap items-center gap-3">
          <p>
            {view.ready === 1 ? 'One match was' : `${view.ready} matches were`} called from stock lines.
            {' '}{view.blocked ?? `Writing them properly costs ${price(view.price_usd)} of today's AI budget. The results don't change.`}
          </p>
          {!view.blocked && (
            <button type="button" onClick={() => void start()}
              className="rounded bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500">Re-voice the show</button>
          )}
        </div>
      )}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
