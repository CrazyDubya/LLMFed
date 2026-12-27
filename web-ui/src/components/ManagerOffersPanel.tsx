import { useEffect, useState } from 'react';
import { api, type ManagerOffer } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'px-2 py-1 rounded text-xs border border-gray-700 text-gray-200 hover:border-gray-500 disabled:opacity-50';

/** Another player wants to manage you: what they bring and what they take. */
export default function ManagerOffersPanel({ worldId, wrestlerId, dayKey }: { worldId: string; wrestlerId: string; dayKey?: string | null }) {
  const [offers, setOffers] = useState<ManagerOffer[]>([]);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getManagerOffers(worldId, wrestlerId, controller.signal)
      .then(data => { if (!controller.signal.aborted && Array.isArray(data)) setOffers(data); })
      .catch(() => { /* no offers to show */ });
    return () => controller.abort();
  }, [worldId, wrestlerId, dayKey]);

  const answer = async (offer: ManagerOffer, yes: boolean) => {
    setBusy(true);
    setError('');
    try {
      setSaid((await api.answerManager(worldId, wrestlerId, offer.manager_id, yes)).text);
      setOffers(list => list.filter(o => o.manager_id !== offer.manager_id));
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  if (offers.length === 0 && !said) return null;
  return (
    <section aria-labelledby="manager-offers" className="bg-panel rounded-lg border border-gray-800 p-4 space-y-3">
      <h3 id="manager-offers" className="text-white font-medium">Managers who want you</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {said && <p role="status" className="text-sm text-gray-300">{said}</p>}
      {offers.map(o => (
        <div key={o.manager_id} className="rounded bg-surface p-3 space-y-2 text-sm text-gray-200">
          <p>{o.name} asks {o.cut}% of your pay.</p>
          <p className="text-xs text-gray-400">Mic {o.mic_skill}, charisma {o.charisma}, name in the business {o.standing} of 100.</p>
          <div className="flex gap-2">
            <button type="button" className={button} disabled={busy} onClick={() => void answer(o, true)}>Sign with {o.name}</button>
            <button type="button" className={button} disabled={busy} onClick={() => void answer(o, false)}>No thanks</button>
          </div>
        </div>
      ))}
    </section>
  );
}
