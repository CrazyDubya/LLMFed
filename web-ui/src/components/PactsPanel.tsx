import { useEffect, useState } from 'react';
import { api, type PactOffer, type PactsView, type PromotionPact } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-50';
const field = 'w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-sm text-gray-100';
const stars = (n: number | null) => n === null ? 'no shows yet' : `${n.toFixed(2)}★`;

const STATUS: Record<PromotionPact['status'], string> = {
  proposed: 'Waiting for an answer', active: 'On', collecting: 'Paying up', settled: 'Settled', void: 'Off',
  declined: 'Turned down', withdrawn: 'Taken back', expired: 'No answer',
};

function stakeWords(p: PromotionPact): string {
  return p.stake === 'star' ? `${p.your_star} against ${p.their_star}` : 'a week off the air';
}

/** Bets between promotions: the better four weeks of shows wins, and the loser really pays. */
export default function PactsPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [view, setView] = useState<PactsView | null>(null);
  const [partner, setPartner] = useState('');
  const [stake, setStake] = useState<'star' | 'dark'>('dark');
  const [mine, setMine] = useState('');
  const [theirs, setTheirs] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getPacts(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.pacts)) setView(data); })
      .catch(() => { /* the world tab works without it */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view || (view.partners.length === 0 && view.pacts.length === 0)) return null;
  const them = view.partners.find(p => p.federation_id === partner);
  const canLend = (roster: PactsView['roster']) => roster.filter(w => w.max_loan_weeks >= view.loan_weeks);
  const ready = !!them && (stake === 'dark' || (!!mine && !!theirs));

  const act = async (fn: () => Promise<PactsView>) => {
    setBusy(true);
    setError('');
    try {
      setView(await fn());
      setPartner('');
      setMine('');
      setTheirs('');
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const offer = (): PactOffer => ({ pact_kind: 'bet', partner_federation_id: partner, stake, ...(stake === 'star' ? { mine, theirs } : {}) });

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-3" aria-labelledby="pacts-heading">
      <div>
        <h3 id="pacts-heading" className="text-sm font-semibold text-amber-300">Bet against another promotion</h3>
        <p className="text-xs text-gray-400">
          {view.bet_weeks} weeks, and the better average show wins. The loser lends a star for {view.loan_weeks} weeks or runs no
          weekly TV for one. You&apos;ve averaged {stars(view.average)} over the last four weeks.
        </p>
      </div>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {view.pacts.length > 0 && (
        <ul className="divide-y divide-gray-800 text-sm text-gray-200">
          {view.pacts.map(p => (
            <li key={p.id} className="space-y-1 py-2">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span>{p.with}, for {stakeWords(p)}. <span className="text-xs text-gray-500">{STATUS[p.status]}{p.status === 'active' ? ` until ${p.ends_on}` : ''}</span></span>
                {p.status === 'proposed' && (p.yours
                  ? <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.withdrawPact(federationId, p.id))}>Take it back</button>
                  : <span className="flex gap-2">
                    <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.answerPact(federationId, p.id, true))}>Take the bet</button>
                    <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.answerPact(federationId, p.id, false))}>No thanks</button>
                  </span>)}
              </div>
              {p.standing && <p className="text-xs text-gray-400">So far: you {stars(p.standing.you)}, them {stars(p.standing.them)}.</p>}
              {p.outcome && <p className={`text-xs ${p.won === null ? 'text-gray-400' : p.won ? 'text-green-400' : 'text-red-400'}`}>{p.outcome}</p>}
            </li>
          ))}
        </ul>
      )}

      {view.partners.length > 0 && (
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="text-xs text-gray-400 space-y-1"><span>Against</span>
            <select className={field} value={partner} onChange={e => { setPartner(e.target.value); setTheirs(''); }}>
              <option value="">Pick a promotion</option>
              {view.partners.map(p => <option key={p.federation_id} value={p.federation_id}>{p.name} ({stars(p.average)})</option>)}
            </select>
          </label>
          <label className="text-xs text-gray-400 space-y-1"><span>The loser</span>
            <select className={field} value={stake} onChange={e => setStake(e.target.value as 'star' | 'dark')}>
              <option value="dark">runs no weekly TV for a week</option>
              <option value="star">lends a star for {view.loan_weeks} weeks</option>
            </select>
          </label>
          {stake === 'star' && them && ([['You put up', mine, setMine, view.roster], ['They put up', theirs, setTheirs, them.roster]] as const).map(
            ([label, value, set, roster]) => (
              <label key={label} className="text-xs text-gray-400 space-y-1"><span>{label}</span>
                <select className={field} value={value} onChange={e => set(e.target.value)}>
                  <option value="">Pick someone</option>
                  {canLend(roster).map(w => <option key={w.wrestler_id} value={w.wrestler_id}>{w.name}</option>)}
                </select>
              </label>
            ))}
          <button type="button" className={button} disabled={busy || !ready} onClick={() => void act(() => api.offerPact(federationId, offer()))}>
            Offer the bet
          </button>
        </div>
      )}
    </section>
  );
}
