import { useEffect, useState } from 'react';
import { api, type PactOffer, type PactsView, type PromotionPact } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-50';
const field = 'w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-sm text-gray-100';
const stars = (n: number | null) => n === null ? 'no shows yet' : `${n.toFixed(2)}★`;

const STATUS: Record<PromotionPact['status'], string> = {
  proposed: 'Waiting for an answer', active: 'On', collecting: 'Paying up', settled: 'Settled', void: 'Off',
  broken: 'Broken', declined: 'Turned down', withdrawn: 'Taken back', expired: 'No answer',
};

const dollars = (n: number | null) => `$${(n ?? 0).toLocaleString('en-US')}`;

/** A dare's numbers in its own unit. */
function amount(measure: string | null, n: number | null): string {
  if (n === null) return 'private';
  return measure === 'rating' ? stars(n) : measure === 'money' ? `${n < 0 ? '-' : ''}${dollars(Math.abs(n))}` : n.toLocaleString('en-US');
}

const OFFER_WORDS: Record<PactOffer['pact_kind'], string> = { bet: 'Offer the bet', no_poach: 'Offer the pact', dare: 'Send the dare' };
const YES_WORDS: Record<PactOffer['pact_kind'], string> = { bet: 'Take the bet', no_poach: 'Agree', dare: 'Take the dare' };

function stakeWords(p: PromotionPact): string {
  if (p.kind === 'dare') return `a dare to ${p.target}`;
  if (p.kind === 'no_poach') return `no poaching, ${dollars(p.price)} to break it`;
  return p.stake === 'star' ? `${p.your_star} against ${p.their_star}` : 'a week off the air';
}

/** What you've agreed with other promotions: bets the loser really pays, promises not to poach, and dares. */
export default function PactsPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [view, setView] = useState<PactsView | null>(null);
  const [partner, setPartner] = useState('');
  const [kind, setKind] = useState<PactOffer['pact_kind']>('bet');
  const [price, setPrice] = useState('');
  const [measure, setMeasure] = useState('rating');
  const [goal, setGoal] = useState('');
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
  const cost = price === '' ? view.price.suggested : Number(price);
  const dare = view.dares.find(d => d.key === measure);
  const target = goal === '' ? dare?.suggested ?? 0 : Number(goal);
  const ready = !!them && (kind === 'dare' ? !!dare && target >= dare.min && target <= dare.max : kind === 'no_poach' ? cost >= view.price.min && cost <= view.price.max : stake === 'dark' || (!!mine && !!theirs));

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
  const offer = (): PactOffer => kind === 'dare' ? { pact_kind: kind, partner_federation_id: partner, measure, goal: target } : kind === 'no_poach' ? { pact_kind: kind, partner_federation_id: partner, price: cost } : ({ pact_kind: 'bet', partner_federation_id: partner, stake, ...(stake === 'star' ? { mine, theirs } : {}) });

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-3" aria-labelledby="pacts-heading">
      <div>
        <h3 id="pacts-heading" className="text-sm font-semibold text-amber-300">Bets and pacts with other promotions</h3>
        <p className="text-xs text-gray-400">
          {kind === 'bet'
            ? <>{view.bet_weeks} weeks, and the better average show wins. The loser lends a star for {view.loan_weeks} weeks or runs no
              weekly TV for one. You&apos;ve averaged {stars(view.average)} over the last four weeks.</>
            : kind === 'dare'
              ? 'A quarter to hit the same target. Hit it, or get closer than they do, and the trophy is yours. Nothing else is at stake.'
              : 'For half a year neither side signs the other\'s people. Whoever does pays the price on the spot. Loans and trades are fine.'}
        </p>
      </div>
      {view.trophies > 0 && <p className="text-xs text-amber-300">Dares won: {view.trophies}</p>}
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
                    <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.answerPact(federationId, p.id, true))}>{YES_WORDS[p.kind]}</button>
                    <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.answerPact(federationId, p.id, false))}>No thanks</button>
                  </span>)}
              </div>
              {p.standing && <p className="text-xs text-gray-400">So far: you {p.kind === 'dare' ? amount(p.measure, p.standing.you) : stars(p.standing.you)}, them{' '}
                {p.kind === 'dare' ? amount(p.measure, p.standing.them) : stars(p.standing.them)}.</p>}
              {p.outcome && <p className={`text-xs ${p.won === null ? 'text-gray-400' : p.won ? 'text-green-400' : 'text-red-400'}`}>{p.outcome}</p>}
            </li>
          ))}
        </ul>
      )}

      {view.partners.length > 0 && (
        <div className="grid gap-2 sm:grid-cols-2">
          <label className="text-xs text-gray-400 space-y-1"><span>What</span>
            <select className={field} value={kind} onChange={e => setKind(e.target.value as PactOffer['pact_kind'])}>
              <option value="bet">A bet on whose shows are better</option>
              <option value="no_poach">A pact not to poach</option>
              <option value="dare">A dare for the quarter</option>
            </select>
          </label>
          <label className="text-xs text-gray-400 space-y-1"><span>With</span>
            <select className={field} value={partner} onChange={e => { setPartner(e.target.value); setTheirs(''); }}>
              <option value="">Pick a promotion</option>
              {view.partners.map(p => <option key={p.federation_id} value={p.federation_id}>{p.name} ({stars(p.average)})</option>)}
            </select>
          </label>
          {kind === 'dare' && dare && (
            <>
              <label className="text-xs text-gray-400 space-y-1"><span>The target</span>
                <select className={field} value={measure} onChange={e => { setMeasure(e.target.value); setGoal(''); }}>
                  {view.dares.map(d => <option key={d.key} value={d.key}>{d.title}</option>)}
                </select>
              </label>
              <label className="text-xs text-gray-400 space-y-1"><span>How much</span>
                <input type="number" className={field} min={dare.min} max={dare.max} step={measure === 'rating' ? 0.05 : 1}
                  placeholder={String(dare.suggested)} value={goal} onChange={e => setGoal(e.target.value)} />
              </label>
            </>
          )}
          {kind === 'no_poach' && (
            <label className="text-xs text-gray-400 space-y-1"><span>What breaking it costs</span>
              <input type="number" className={field} min={view.price.min} max={view.price.max} step={1000} placeholder={String(view.price.suggested)}
                value={price} onChange={e => setPrice(e.target.value)} />
            </label>
          )}
          {kind === 'bet' && <label className="text-xs text-gray-400 space-y-1"><span>The loser</span>
            <select className={field} value={stake} onChange={e => setStake(e.target.value as 'star' | 'dark')}>
              <option value="dark">runs no weekly TV for a week</option>
              <option value="star">lends a star for {view.loan_weeks} weeks</option>
            </select>
          </label>}
          {kind === 'bet' && stake === 'star' && them && ([['You put up', mine, setMine, view.roster], ['They put up', theirs, setTheirs, them.roster]] as const).map(
            ([label, value, set, roster]) => (
              <label key={label} className="text-xs text-gray-400 space-y-1"><span>{label}</span>
                <select className={field} value={value} onChange={e => set(e.target.value)}>
                  <option value="">Pick someone</option>
                  {canLend(roster).map(w => <option key={w.wrestler_id} value={w.wrestler_id}>{w.name}</option>)}
                </select>
              </label>
            ))}
          <button type="button" className={button} disabled={busy || !ready} onClick={() => void act(() => api.offerPact(federationId, offer()))}>
            {OFFER_WORDS[kind]}
          </button>
        </div>
      )}
    </section>
  );
}
