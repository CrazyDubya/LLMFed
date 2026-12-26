import { useId, useState } from 'react';
import type { DraftOrders } from '../api/client';

export type OrderKind = 'must_use' | 'winners' | 'keep_off' | 'keep_apart';
export interface DraftOrder { kind: OrderKind; wrestler: string; other?: string }
type Person = { id: string; name: string };

const KINDS: Record<OrderKind, string> = {
  must_use: 'Must be on the card', winners: 'Has to win', keep_off: 'Keep off the card', keep_apart: 'Keep apart',
};
const field = 'rounded border border-gray-700 bg-black px-2 py-1 text-sm text-white';

/** The request body for a list of orders, or undefined when there are none. */
export function toDraftOrders(orders: DraftOrder[], matches: string): DraftOrders | undefined {
  const count = Number(matches);
  const of = (kind: OrderKind) => orders.filter(o => o.kind === kind).map(o => o.wrestler);
  if (orders.length === 0 && !(count > 0)) return undefined;
  return {
    must_use: of('must_use'), winners: of('winners'), keep_off: of('keep_off'),
    keep_apart: orders.filter(o => o.kind === 'keep_apart' && o.other).map(o => [o.wrestler, o.other as string]),
    matches: count > 0 ? count : null,
  };
}

/** Orders for the booker before it drafts: who must be on, who wins, who to keep apart, and how many matches. */
export default function DraftOrdersForm({ roster, orders, matches, onOrders, onMatches }: {
  roster: Person[]; orders: DraftOrder[]; matches: string;
  onOrders: (next: DraftOrder[]) => void; onMatches: (next: string) => void;
}) {
  const id = useId();
  const [kind, setKind] = useState<OrderKind>('must_use');
  const [wrestler, setWrestler] = useState('');
  const [other, setOther] = useState('');
  const name = (wid?: string) => roster.find(w => w.id === wid)?.name ?? 'Someone';
  const ready = !!wrestler && (kind !== 'keep_apart' || (!!other && other !== wrestler));

  function add() {
    onOrders([...orders, { kind, wrestler, ...(kind === 'keep_apart' ? { other } : {}) }]);
    setWrestler('');
    setOther('');
  }

  return (
    <details className="mt-3 text-sm text-gray-300">
      <summary className="cursor-pointer text-gray-400">Orders for the booker{orders.length > 0 && ` (${orders.length})`}</summary>
      <div className="mt-2 flex flex-wrap items-end gap-2">
        <select aria-label="Order" className={field} value={kind} onChange={e => setKind(e.target.value as OrderKind)}>
          {Object.entries(KINDS).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
        </select>
        <select aria-label="Wrestler" className={field} value={wrestler} onChange={e => setWrestler(e.target.value)}>
          <option value="">Pick a wrestler</option>
          {roster.map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
        </select>
        {kind === 'keep_apart' && (
          <select aria-label="From" className={field} value={other} onChange={e => setOther(e.target.value)}>
            <option value="">From whom</option>
            {roster.filter(w => w.id !== wrestler).map(w => <option key={w.id} value={w.id}>{w.name}</option>)}
          </select>
        )}
        <button type="button" disabled={!ready} onClick={add}
          className="rounded border border-amber-800 px-3 py-1 text-xs text-amber-300 disabled:opacity-50">
          Add order
        </button>
        <label htmlFor={`${id}-matches`} className="ml-auto text-xs text-gray-400">Matches</label>
        <input id={`${id}-matches`} type="number" min={1} max={12} placeholder="Any" value={matches}
          onChange={e => onMatches(e.target.value)} className={`${field} w-16`} />
      </div>
      {orders.length > 0 && (
        <ul className="mt-2 space-y-1">
          {orders.map((order, index) => {
            const text = order.kind === 'keep_apart'
              ? `Keep ${name(order.wrestler)} and ${name(order.other)} apart`
              : `${name(order.wrestler)}: ${KINDS[order.kind].toLowerCase()}`;
            return (
              <li key={`${index}-${text}`} className="flex items-center justify-between gap-2">
                <span>{text}</span>
                <button type="button" aria-label={`Remove order: ${text}`}
                  onClick={() => onOrders(orders.filter((_, i) => i !== index))}
                  className="text-xs text-gray-400 hover:text-red-400">
                  Remove
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </details>
  );
}
