import { useEffect, useState } from 'react';
import { api, type Commission } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-0.5 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';

/** The rules where this show is, and which of them the card breaks as it stands. */
export default function CommissionPanel({ showId, cardKey }: { showId: string; cardKey: string }) {
  const [data, setData] = useState<Commission | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getCommission(showId, controller.signal)
      .then(found => { if (!controller.signal.aborted && Array.isArray(found?.rules)) setData(found); })
      .catch(() => { /* the card works without it */ });
    return () => controller.abort();
  }, [showId, cardKey]);

  if (!data || (data.rules.length === 0 && !data.banned_until)) return null;
  const act = async (fn: () => Promise<Commission>) => {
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
  const faults = data.rules.filter(r => r.broken).length;

  return (
    <section aria-labelledby="commission" className="mt-4 space-y-2 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h3 id="commission" className="font-medium text-white">{data.region} commission</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      <ul className="space-y-1">
        {data.rules.map(r => (
          <li key={r.key} className={r.broken ? 'text-red-300' : ''}>
            {r.text}{r.broken && <span className="block text-xs">This card breaks it. {r.broken}</span>}
          </li>
        ))}
      </ul>
      {data.wants_doctor && (
        <label className="flex items-center gap-2 text-xs">
          <input type="checkbox" checked={data.doctor} disabled={busy}
            onChange={e => { const doctor = e.target.checked; void act(() => api.setShowDoctor(showId, doctor)); }} />
          Have a doctor at ringside, ${data.doctor_cost.toLocaleString()} on the night
        </label>
      )}
      <p className="text-xs text-gray-400">
        {!data.warned ? 'Breaking a rule here the first time gets you a warning.'
          : `${data.strikes} of ${data.strikes_most} strikes this year. ${faults > 0 ? `This card would cost $${(data.fine * faults).toLocaleString()} in fines.` : `Each broken rule is $${data.fine.toLocaleString()} and a strike.`}`}
      </p>
      {data.banned_until && data.buy_back && (
        <p className="text-xs text-red-300">
          You can't book new shows here until {data.banned_until}. This one still goes ahead.{' '}
          <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.buyBackLicence(showId))}>
            Buy the licence back for ${data.buy_back.cost.toLocaleString()} (from {data.buy_back.from})
          </button>
        </p>
      )}
    </section>
  );
}
