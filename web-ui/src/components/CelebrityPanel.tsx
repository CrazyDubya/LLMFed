import { useCallback, useEffect, useState } from 'react';
import { api, type CelebrityOptions } from '../api/client';
import { getErrorMessage } from '../utils/errors';

interface CelebrityPanelProps {
  showId: string;
  roster?: { id: string; name: string }[];
}

const button = 'px-2 py-1 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';
const dollars = (n: number) => `$${Math.round(n).toLocaleString('en-US')}`;

/** Book a celebrity guest for the show: their pull, their fee, and the risk if they get involved. */
export default function CelebrityPanel({ showId, roster = [] }: CelebrityPanelProps) {
  const [view, setView] = useState<CelebrityOptions | null>(null);
  const [pick, setPick] = useState('');
  const [role, setRole] = useState('ringside');
  const [partner, setPartner] = useState('');
  const [trainer, setTrainer] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback((signal?: AbortSignal) => {
    api.getCelebrityOptions(showId, signal)
      .then(data => { if (!signal?.aborted && data && Array.isArray(data.pool)) setView(data); })
      .catch(e => { if (!signal?.aborted) setError(getErrorMessage(e)); });
  }, [showId]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError('');
    try {
      await fn();
      setPick('');
      load();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  if (!view) return null;
  const booked = view.booked;
  const chosen = view.pool.find(c => c.key === pick);
  const wrestles = role === 'wrestles';
  const tooSoon = wrestles && (view.train_days ?? 0) < (view.min_train_days ?? 14);
  const training = booked?.training;
  return (
    <section className="mt-3 bg-panel rounded border border-gray-800 p-3 space-y-2" aria-labelledby="celebrity-heading">
      <h3 id="celebrity-heading" className="text-sm font-semibold text-amber-300">Celebrity guest</h3>
      {error && <p className="text-xs text-red-400" role="alert">{error}</p>}
      {booked ? (
        <div className="flex flex-wrap items-center gap-2 text-sm" data-testid="celebrity-booked">
          <span className="text-gray-100">{booked.name}</span>
          <span className="text-gray-400">({booked.known_for}), {booked.role_label?.toLowerCase()}, fee {dollars(booked.fee)}</span>
          <button type="button" className={button} disabled={busy} onClick={() => act(() => api.cancelCelebrity(showId))}>
            Call off
          </button>
          {training && (
            <p className="w-full text-xs text-gray-400" data-testid="celebrity-training">
              Training to team with {training.partner}: {training.now}/100 now, {training.by_show}/100 by the show, and a{' '}
              {Math.round(training.risk * 100)}% chance of an embarrassing night.{' '}
              {training.match_booked ? 'Their match is on the card.'
                : `Book ${training.partner} alone in a handicap match on this card, or they'll only wave from ringside.`}
            </p>
          )}
        </div>
      ) : (
        <>
          <p className="text-xs text-gray-500">
            A famous face pulls in viewers who don't watch wrestling. Involving them doubles the pull, but wrestling fans
            dock non-athletes, and it can go wrong on air.
            {view.fatigued && ' Fans have seen a celebrity on one of your last two shows, so this one would pull half as much.'}
          </p>
          <div className="flex flex-wrap items-end gap-2">
            <label className="text-xs text-gray-400">
              Who
              <select className="ml-1 bg-surface border border-gray-700 rounded p-1 text-sm text-white" value={pick}
                onChange={e => setPick(e.target.value)}>
                <option value="">Pick a celebrity</option>
                {view.pool.map(c => (
                  <option key={c.key} value={c.key}>{c.name}, {c.known_for} (fame {c.fame}, {dollars(c.fee)})</option>
                ))}
              </select>
            </label>
            <label className="text-xs text-gray-400">
              Role
              <select className="ml-1 bg-surface border border-gray-700 rounded p-1 text-sm text-white" value={role}
                onChange={e => setRole(e.target.value)}>
                {view.roles.map(r => <option key={r.key} value={r.key}>{r.label}</option>)}
              </select>
            </label>
            {wrestles && ([['Teams with', partner, setPartner], ['Trained by', trainer, setTrainer]] as const).map(([label, value, set]) => (
              <label key={label} className="text-xs text-gray-400">
                {label}
                <select className="ml-1 bg-surface border border-gray-700 rounded p-1 text-sm text-white" value={value}
                  onChange={e => set(e.target.value)}>
                  <option value="">{label === 'Trained by' ? 'Nobody' : 'Pick a wrestler'}</option>
                  {roster.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
                </select>
              </label>
            ))}
            <button type="button" className={button} disabled={busy || !pick || tooSoon || (wrestles && !partner)}
              onClick={() => act(() => (wrestles
                ? api.bookCelebrity(showId, pick, role, { partner_id: partner, ...(trainer ? { trainer_id: trainer } : {}) })
                : api.bookCelebrity(showId, pick, role)))}>
              Book{chosen ? ` for ${dollars(chosen.fee * (wrestles ? 2 : 1))}` : ''}
            </button>
          </div>
          {wrestles && (
            <p className="text-xs text-gray-500">
              {tooSoon ? `They need ${view.min_train_days} days to train, and this show is ${view.train_days} days away.`
                : `They train for the ${view.train_days} days until the show. It brings three times the attention for twice the fee, and the less ready they are, the worse it can go.`}
            </p>
          )}
        </>
      )}
    </section>
  );
}
