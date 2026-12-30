import { useEffect, useState } from 'react';
import { api, type OwnerTarget, type OwnerTargets } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { SectionHeading } from './ui';

interface OwnerTargetsPanelProps {
  federationId: string;
  /** Changes when the day moves on, so progress is read again. */
  dayKey?: string | null;
}

const button = 'px-2 py-1 rounded border border-gray-700 text-gray-200 hover:border-amber-500 disabled:opacity-40';

const dollars = (n: number) => `${n < 0 ? '-' : ''}$${Math.abs(Math.round(n)).toLocaleString('en-US')}`;

const percent = (n: number) => `${Math.round(n * 100)}%`;

function goalText(key: OwnerTarget['key'], goal: number): string {
  if (key === 'rating') return `${goal.toFixed(1)} stars`;
  return key === 'fill' ? percent(goal) : dollars(goal);
}

export function targetLine(t: OwnerTarget): string {
  if (t.key === 'rating') {
    return `${t.label}: average ${t.goal.toFixed(1)} stars or better. So far ${t.actual == null ? 'no shows' : t.actual.toFixed(2)}.`;
  }
  if (t.key === 'fill') {
    return `${t.label}: fill ${percent(t.goal)} of seats on average. So far ${t.actual == null ? 'no shows' : percent(t.actual)}.`;
  }
  const goal = t.goal > 0 ? `at least ${dollars(t.goal)} up` : 'with at least what you started with';
  return `${t.label}: finish the quarter ${goal}. So far ${t.actual == null ? 'even' : dollars(t.actual)}.`;
}

function mark(t: OwnerTarget): { text: string; className: string } {
  if (t.met === null) return { text: 'not yet', className: 'text-gray-500' };
  return t.met ? { text: 'on track', className: 'text-green-400' } : { text: 'behind', className: 'text-red-400' };
}

/** The board's targets for this quarter, progress so far, and how past quarters were graded. */
export default function OwnerTargetsPanel({ federationId, dayKey }: OwnerTargetsPanelProps) {
  const [view, setView] = useState<OwnerTargets | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [away, setAway] = useState<OwnerTarget['key'] | ''>('');

  useEffect(() => {
    const controller = new AbortController();
    api.getOwnerTargets(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.history)) setView(data); })
      .catch(e => { if (!controller.signal.aborted) setError(getErrorMessage(e)); });
    return () => controller.abort();
  }, [federationId, dayKey]);

  async function argue(harder: OwnerTarget['key'], tradeAway?: OwnerTarget['key']) {
    setBusy(true);
    setError('');
    try {
      setView(await api.argueOwnerTarget(federationId, harder, tradeAway));
      setAway('');
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  if (error && !view) return <p className="text-sm text-red-400" role="alert">{error}</p>;
  if (!view || !view.has_board || !view.current) return null;
  const cur = view.current;
  const harder = cur.targets.filter(t => t.could_be != null);
  const swaps = harder.filter(t => t.key !== away);
  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="owner-targets-heading">
      <SectionHeading id="owner-targets-heading" className="text-sm font-semibold text-amber-300">The board's targets for {cur.quarter}</SectionHeading>
      <p className="text-xs text-gray-500">
        {cur.days_left} days left. Each target met pays {dollars(cur.bonus_per_target)}; meeting all {cur.targets.length === 3 ? 'three' : 'of them'} adds a point of prestige.
      </p>
      <ul className="space-y-1 text-sm">
        {cur.targets.map(t => {
          const m = mark(t);
          return (
            <li key={t.key} className="flex justify-between gap-3" data-testid={`target-${t.key}`}>
              <span className="text-gray-200">
                {targetLine(t)}
                {t.pays > 1 && <span className="text-amber-300"> Pays {dollars(cur.bonus_per_target * t.pays)}.</span>}
              </span>
              <span className={`shrink-0 text-xs ${m.className}`}>{m.text}</span>
            </li>
          );
        })}
      </ul>
      {cur.dropped && <p className="text-xs text-gray-500">The board dropped {cur.dropped} this quarter.</p>}
      {cur.can_argue && harder.length > 0 && (
        <div className="border-t border-gray-800 pt-2 space-y-2 text-xs text-gray-300">
          <p className="text-gray-400">Early in the quarter you can argue. Take a harder target for double its bonus:</p>
          <div className="flex flex-wrap gap-2">
            {harder.map(t => (
              <button key={t.key} type="button" disabled={busy} className={button} onClick={() => void argue(t.key)}>
                {t.label}, {goalText(t.key, t.could_be ?? 0)}
              </button>
            ))}
          </div>
          {!cur.dropped && (
            <div className="flex flex-wrap items-center gap-2">
              <label htmlFor="trade-away" className="text-gray-400">Or trade one away:</label>
              <select id="trade-away" value={away} disabled={busy}
                onChange={e => setAway(e.target.value as OwnerTarget['key'] | '')}
                className="rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100">
                <option value="">Choose…</option>
                {cur.targets.filter(t => !t.harder).map(t => <option key={t.key} value={t.key}>{t.label}</option>)}
              </select>
              {away && swaps.map(t => (
                <button key={t.key} type="button" disabled={busy} className={button} onClick={() => void argue(t.key, away)}>
                  for {t.label} at {goalText(t.key, t.could_be ?? 0)}
                </button>
              ))}
            </div>
          )}
        </div>
      )}
      {error && <p className="text-xs text-red-400" role="alert">{error}</p>}
      {view.history.length > 0 && (
        <ul className="border-t border-gray-800 pt-2 space-y-0.5 text-xs text-gray-400" aria-label="Past quarters">
          {view.history.map(h => (
            <li key={h.quarter}>{h.verdict}{h.reward ? ` Bonus ${dollars(h.reward)}.` : ''}</li>
          ))}
        </ul>
      )}
    </section>
  );
}
