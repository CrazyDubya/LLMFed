import { useEffect, useState } from 'react';
import { api, type TouringTitle } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const field = 'rounded border border-gray-700 bg-surface p-1.5 text-sm text-white';

/** One champion shared by several promotions, who visits each in turn. */
export default function TouringTitlePanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [data, setData] = useState<TouringTitle | null>(null);
  const [name, setName] = useState('');
  const [division, setDivision] = useState('open');
  const [invite, setInvite] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getTouringTitle(federationId, controller.signal)
      .then(d => { if (!controller.signal.aborted && d && 'tour' in d) setData(d); })
      .catch(() => { /* the page is fine without it */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!data || (!data.tour && data.promotions.length === 0)) return null;
  const { tour, said } = data;
  const act = async (fn: () => Promise<TouringTitle>) => {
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

  return (
    <section aria-labelledby="touring-title" className="space-y-2 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h3 id="touring-title" className="font-medium text-white">{tour ? tour.name : 'Touring champion'}</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {said && said.refused.length > 0 && <p className="text-xs text-gray-400">{said.refused.join(' and ')} said no.</p>}

      {!tour && (
        <form className="space-y-2" onSubmit={e => { e.preventDefault(); void act(() => api.startTouringTitle(federationId, name, division, invite)); }}>
          <p className="text-xs text-gray-400">Share one champion with other promotions. Every three weeks they visit the next promotion on the tour and defend the title there.</p>
          <div className="flex flex-wrap gap-2">
            <input aria-label="Title name" className={`${field} min-w-48 flex-1`} maxLength={60} value={name} placeholder="Name the title" onChange={e => setName(e.target.value)} />
            <select aria-label="Who it's for" className={field} value={division} onChange={e => setDivision(e.target.value)}>
              <option value="open">Everyone</option>
              <option value="men">Men</option>
              <option value="women">Women</option>
            </select>
          </div>
          <fieldset className="flex flex-wrap gap-x-4 gap-y-1">
            <legend className="text-xs text-gray-400">Ask these promotions</legend>
            {data.promotions.map(p => (
              <label key={p.id} className="flex items-center gap-1.5">
                <input type="checkbox" className="accent-amber-500" checked={invite.includes(p.id)}
                  onChange={e => setInvite(e.target.checked ? [...invite, p.id] : invite.filter(i => i !== p.id))} />
                {p.name}
              </label>
            ))}
          </fieldset>
          <button type="submit" className={button} disabled={busy || name.trim().length < 3 || invite.length === 0}>Start the tour</button>
        </form>
      )}

      {tour && (
        <>
          <p>
            {tour.champion ? <><span className="text-white">{tour.champion}</span>{tour.home && ` of ${tour.home}`} holds it, {tour.defenses} {tour.defenses === 1 ? 'defense' : 'defenses'} in.</> : 'The title is vacant. The next stop fills it.'}
          </p>
          <p className="text-xs text-gray-400">On the tour: {tour.members.join(', ')}.</p>
          {tour.stop
            ? <p>Next: {tour.stop.match} on {tour.stop.host}'s {tour.stop.show}, {tour.stop.on}.</p>
            : <p>The next stop is booked from {tour.next}.</p>}
          {tour.invited && <p>You're invited to share this champion.</p>}
          <div className="flex flex-wrap items-center gap-2">
            {tour.member && tour.can_choose && (tour.roster?.length ?? 0) > 0 && (
              <label className="flex items-center gap-2 text-xs text-gray-400">
                When they come to you, they meet
                <select className={field} disabled={busy} value={tour.challenger ?? ''} onChange={e => void act(() => api.chooseChallenger(federationId, e.target.value || null))}>
                  <option value="">Your biggest name</option>
                  {tour.roster!.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
                </select>
              </label>
            )}
            {!tour.member && <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.joinTouringTitle(federationId))}>Join the tour</button>}
            {(tour.member || tour.invited) && (
              <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.leaveTouringTitle(federationId))}>{tour.member ? 'Leave the tour' : 'No thanks'}</button>
            )}
          </div>
          {tour.past.length > 0 && (
            <details>
              <summary className="cursor-pointer text-xs text-gray-400">Stops so far</summary>
              <ul className="mt-1 space-y-1 text-xs">
                {tour.past.map(p => <li key={`${p.on}-${p.show}`}>{p.on}, {p.show}: {p.match}. {p.changed ? 'New champion' : 'Champion'}: {p.champion ?? 'none'}.</li>)}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}
