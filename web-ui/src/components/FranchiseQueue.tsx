import { useState } from 'react';
import { api, type FranchiseDesk, type FranchiseOrder } from '../api/client';
import type { FranchisePartProps } from './FranchisePanel';

const field = 'max-w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-sm text-gray-100';
const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';
const FALLBACKS: Record<FranchiseOrder['fallback'], string> = {
  wait: 'keep trying', next_best: 'do the next best thing', skip: 'drop it', ask: 'ask me',
};
// What each blank asks for, and where its choices come from.
const LABELS: Record<string, string> = {
  wrestler_id: 'Who', rival_id: 'Against', championship_id: 'Title', tier: 'Level', region: 'Where', culture: 'Culture',
  plan: 'Plan', date: 'Date', year: 'Year', amount: 'Amount ($)', count: 'Wrestlers', value: 'Popularity',
  tickets: 'Tickets', production: 'Production',
};
const LEVELS = {
  tickets: ['cheap', 'standard', 'premium'], production: ['lean', 'standard', 'lavish'],
};

type Choice = { value: string; label: string };

function choicesFor(desk: FranchiseDesk, move: string, need: string): Choice[] | null {
  const c = desk.choices;
  const named = (rows: { id: string; name: string }[]) => rows.map(r => ({ value: r.id, label: r.name }));
  const keyed = (rows: { key: string; label: string }[]) => rows.map(r => ({ value: r.key, label: r.label }));
  switch (need) {
    case 'wrestler_id': return named(move === 'sign' ? c.free_agents : c.roster);
    case 'rival_id': return named(c.roster);
    case 'championship_id': return named(c.titles);
    case 'tier': return keyed(c.tiers);
    case 'region': return keyed(c.regions);
    case 'culture': return keyed(c.cultures);
    case 'plan': return keyed(c.plans);
    case 'tickets':
    case 'production': return LEVELS[need].map(l => ({ value: l, label: l }));
    default: return null;
  }
}

const NUMBERS = new Set(['year', 'amount', 'count', 'value']);

/** Planned moves, in order: what, when, and what to do if it can't be done. */
export default function FranchiseQueue({ desk, busy, act, federationId }: FranchisePartProps) {
  const [move, setMove] = useState('');
  const [when, setWhen] = useState('now');
  const [blanks, setBlanks] = useState<Record<string, string>>({});
  const [whenBlanks, setWhenBlanks] = useState<Record<string, string>>({});
  const [fallback, setFallback] = useState('wait');
  const [yearly, setYearly] = useState(false);
  const [after, setAfter] = useState('');

  // Guidance changes are easier to set from the form above, one season at a time through the API.
  const offered = desk.moves.filter(m => m.key !== 'change_guidance');
  const needs = move === 'set_prices' ? ['tickets', 'production'] : desk.moves.find(m => m.key === move)?.needs ?? [];
  const whenNeeds = desk.whens.find(w => w.key === when)?.needs ?? [];
  const ready = !!move && whenNeeds.every(n => whenBlanks[n])
    && (move === 'set_prices' ? needs.some(n => blanks[n]) : needs.every(n => blanks[n]));

  const blank = (need: string, value: string, set: (v: string) => void, forMove: string) => {
    const options = choicesFor(desk, forMove, need);
    return (
      <label key={need} className="block max-w-full text-xs text-gray-400">
        {LABELS[need] ?? need}
        {options ? (
          <select value={value} className={`${field} mt-1 block`} onChange={e => set(e.target.value)}>
            <option value="">Pick…</option>
            {options.map(o => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        ) : (
          <input type={need === 'date' ? 'date' : 'number'} value={value} className={`${field} mt-1 block w-36`}
            onChange={e => set(e.target.value)} />
        )}
      </label>
    );
  };

  const add = async () => {
    const filled = Object.fromEntries(needs.filter(n => blanks[n]).map(n => [n, blanks[n]]));
    const moment = Object.fromEntries(whenNeeds.map(n => [n, NUMBERS.has(n) ? Number(whenBlanks[n]) : whenBlanks[n]]));
    const ok = await act(() => api.addFranchiseOrder(federationId, {
      move, params: filled, when: { type: when, ...moment }, fallback, repeat: yearly ? 'season' : 'never',
      ...(after ? { after_order_id: after } : {}),
    }));
    if (ok) {
      setMove(''); setBlanks({}); setWhen('now'); setWhenBlanks({}); setAfter(''); setYearly(false); setFallback('wait');
    }
  };
  const shift = (index: number, by: number) => {
    const ids = desk.queue.map(q => q.id);
    [ids[index], ids[index + by]] = [ids[index + by], ids[index]];
    return act(() => api.reorderFranchise(federationId, ids));
  };

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="queue-heading">
      <h3 id="queue-heading" className="text-sm font-semibold text-amber-300">The queue</h3>
      <p className="text-xs text-gray-400">Moves you've already decided on. They run in order, whether or not autopilot is on.</p>
      {desk.queue.length === 0 && <p className="text-sm text-gray-500">Nothing planned yet.</p>}
      <ol className="divide-y divide-gray-800" aria-label="Planned moves">
        {desk.queue.map((q, i) => (
          <li key={q.id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
            <div className="min-w-0">
              <span className="text-gray-100">{i + 1}. {q.what}</span>
              <span className="block text-xs text-gray-400">
                {q.when_text}
                {q.after_order_id && desk.queue.some(o => o.id === q.after_order_id)
                  ? `, after "${desk.queue.find(o => o.id === q.after_order_id)!.what}"` : ''}
                {q.repeat === 'season' ? ', every year' : ''}. If it can't be done, {FALLBACKS[q.fallback]}.
              </span>
              {q.note && <span className="block text-xs text-amber-300">Tried {q.tries} time{q.tries === 1 ? '' : 's'}: {q.note}</span>}
            </div>
            <span className="flex gap-1">
              <button type="button" className={button} disabled={busy || i === 0} aria-label={`Move "${q.what}" up`} onClick={() => shift(i, -1)}>↑</button>
              <button type="button" className={button} disabled={busy || i === desk.queue.length - 1} aria-label={`Move "${q.what}" down`} onClick={() => shift(i, 1)}>↓</button>
              <button type="button" className={button} disabled={busy} aria-label={`Take "${q.what}" out`}
                onClick={() => act(() => api.cancelFranchiseOrder(federationId, q.id))}>Remove</button>
            </span>
          </li>
        ))}
      </ol>

      <div className="flex flex-wrap items-end gap-3 border-t border-gray-800 pt-3">
        <label className="block max-w-full text-xs text-gray-400">
          Plan a move
          <select value={move} className={`${field} mt-1 block`} onChange={e => { setMove(e.target.value); setBlanks({}); }}>
            <option value="">Pick a move…</option>
            {offered.map(m => <option key={m.key} value={m.key}>{m.label}</option>)}
          </select>
        </label>
        {needs.map(n => blank(n, blanks[n] ?? '', v => setBlanks({ ...blanks, [n]: v }), move))}
        {move && (
          <>
            <label className="block max-w-full text-xs text-gray-400">
              When
              <select value={when} className={`${field} mt-1 block`} onChange={e => { setWhen(e.target.value); setWhenBlanks({}); }}>
                {desk.whens.map(w => <option key={w.key} value={w.key}>{w.label}</option>)}
              </select>
            </label>
            {whenNeeds.map(n => blank(n, whenBlanks[n] ?? '', v => setWhenBlanks({ ...whenBlanks, [n]: v }), ''))}
            {desk.queue.length > 0 && (
              <label className="block max-w-full text-xs text-gray-400">
                After
                <select value={after} className={`${field} mt-1 block`} onChange={e => setAfter(e.target.value)}>
                  <option value="">Nothing in particular</option>
                  {desk.queue.map(q => <option key={q.id} value={q.id}>{q.what}</option>)}
                </select>
              </label>
            )}
            <label className="block max-w-full text-xs text-gray-400">
              If it can't be done
              <select value={fallback} className={`${field} mt-1 block`} onChange={e => setFallback(e.target.value)}>
                {Object.entries(FALLBACKS).map(([k, label]) => <option key={k} value={k}>{label}</option>)}
              </select>
            </label>
            <label className="flex items-center gap-2 pb-1 text-sm text-gray-200">
              <input type="checkbox" checked={yearly} onChange={e => setYearly(e.target.checked)} /> Every year
            </label>
            <button type="button" className={button} disabled={busy || !ready} onClick={add}>Add to the queue</button>
          </>
        )}
      </div>

      {desk.queue_done.length > 0 && (
        <details className="text-sm">
          <summary className="cursor-pointer text-xs text-gray-400">Finished moves</summary>
          <ul className="mt-1 space-y-1 text-xs text-gray-400">
            {desk.queue_done.map(q => <li key={q.id}>{q.finished_on}: {q.what} ({q.status}). {q.note}</li>)}
          </ul>
        </details>
      )}
    </section>
  );
}
