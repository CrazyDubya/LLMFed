import { useState } from 'react';
import { api, type FranchiseDecision, type FranchiseOption } from '../api/client';
import type { FranchisePartProps } from './FranchisePanel';

const button = 'rounded border border-gray-700 px-3 py-1 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';
const SOURCE: Record<string, string> = { guidance: 'Autopilot', queue: 'Your queue', owner: 'You' };

export function optionLine(o: FranchiseOption): string {
  if (o.blocked) return `${o.label}: ruled out, ${o.blocked}`;
  const parts = [o.for?.length ? `for: ${o.for.join(', ')}` : '', o.against?.length ? `against: ${o.against.join(', ')}` : ''].filter(Boolean);
  return parts.length ? `${o.label} (${parts.join('; ')})` : o.label;
}

/** The decisions waiting on the owner (`waiting`), or the ones already made (`made`), with what was weighed and what came of them. */
export default function FranchiseRecord({ desk, busy, act, federationId, part }: FranchisePartProps & { part: 'waiting' | 'made' }) {
  const [all, setAll] = useState(false);

  if (part === 'waiting') {
    if (!desk.waiting.length) return null;
    return (
      <section className="bg-panel rounded-lg p-4 border border-amber-700 space-y-3" aria-labelledby="calls-heading">
        <h3 id="calls-heading" className="text-sm font-semibold text-amber-300">Your call</h3>
        <ul className="space-y-4">
          {desk.waiting.map(d => (
            <li key={d.id} className="space-y-2">
              <p className="text-sm text-gray-100">{d.headline}</p>
              {d.reason && <p className="text-xs text-gray-400">{d.reason}</p>}
              <div className="flex flex-wrap gap-2">
                {d.options.filter(o => !o.blocked).map(o => (
                  <button key={o.key} type="button" className={button} disabled={busy}
                    onClick={() => act(() => api.answerFranchise(federationId, d.id, o.key))}>{o.label}</button>
                ))}
                {!d.options.some(o => o.key === 'nothing') && (
                  <button type="button" className={button} disabled={busy}
                    onClick={() => act(() => api.answerFranchise(federationId, d.id, null))}>Leave it</button>
                )}
              </div>
              {d.answer_by && (
                <p className="text-xs text-gray-500">
                  {desk.guidance.if_no_answer === 'decide' ? 'It decides for you' : 'It lets this go'} on {d.answer_by}.
                </p>
              )}
            </li>
          ))}
        </ul>
      </section>
    );
  }

  const shown = desk.decisions.filter(d => all || d.weight > 1);
  const row = (d: FranchiseDecision) => (
    <li key={d.id} className="py-2">
      <details>
        <summary className="cursor-pointer text-sm text-gray-100">
          <span className="text-xs text-gray-500">{d.game_date} · {SOURCE[d.source] ?? d.source} · </span>{d.headline}
        </summary>
        <div className="mt-1 space-y-1 pl-4 text-xs text-gray-400">
          {d.reason && <p>{d.reason}</p>}
          {d.options.length > 1 && (
            <ul className="list-disc pl-4" aria-label="What it weighed">
              {d.options.map(o => <li key={o.key}>{optionLine(o)}</li>)}
            </ul>
          )}
        </div>
      </details>
      {d.outcome && <p className="pl-4 text-xs text-gray-400">What came of it: {d.outcome}</p>}
    </li>
  );
  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="record-heading">
      <div className="flex items-baseline justify-between gap-2">
        <h3 id="record-heading" className="text-sm font-semibold text-amber-300">What it decided, and why</h3>
        <label className="flex items-center gap-2 text-xs text-gray-400">
          <input type="checkbox" checked={all} onChange={e => setAll(e.target.checked)} /> Show the routine ones
        </label>
      </div>
      {shown.length ? <ul className="divide-y divide-gray-800">{shown.map(row)}</ul>
        : <p className="text-sm text-gray-500">Nothing decided yet.</p>}
    </section>
  );
}
