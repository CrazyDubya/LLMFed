import { useEffect, useState } from 'react';
import { api, type OwnerTarget, type OwnerTargets } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { SectionHeading } from './ui';

interface OwnerTargetsPanelProps {
  federationId: string;
  /** Changes when the day moves on, so progress is read again. */
  dayKey?: string | null;
}

const dollars = (n: number) => `${n < 0 ? '-' : ''}$${Math.abs(Math.round(n)).toLocaleString('en-US')}`;

export function targetLine(t: OwnerTarget): string {
  if (t.key === 'rating') {
    return `${t.label}: average ${t.goal.toFixed(1)} stars or better. So far ${t.actual == null ? 'no shows' : t.actual.toFixed(2)}.`;
  }
  if (t.key === 'fill') {
    const pct = (n: number) => `${Math.round(n * 100)}%`;
    return `${t.label}: fill ${pct(t.goal)} of seats on average. So far ${t.actual == null ? 'no shows' : pct(t.actual)}.`;
  }
  return `${t.label}: finish the quarter with at least what you started with. So far ${t.actual == null ? 'even' : dollars(t.actual)}.`;
}

function mark(t: OwnerTarget): { text: string; className: string } {
  if (t.met === null) return { text: 'not yet', className: 'text-gray-500' };
  return t.met ? { text: 'on track', className: 'text-green-400' } : { text: 'behind', className: 'text-red-400' };
}

/** The board's targets for this quarter, progress so far, and how past quarters were graded. */
export default function OwnerTargetsPanel({ federationId, dayKey }: OwnerTargetsPanelProps) {
  const [view, setView] = useState<OwnerTargets | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getOwnerTargets(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.history)) setView(data); })
      .catch(e => { if (!controller.signal.aborted) setError(getErrorMessage(e)); });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (error) return <p className="text-sm text-red-400" role="alert">{error}</p>;
  if (!view || !view.has_board || !view.current) return null;
  const cur = view.current;
  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="owner-targets-heading">
      <SectionHeading id="owner-targets-heading" className="text-sm font-semibold text-amber-300">The board's targets for {cur.quarter}</SectionHeading>
      <p className="text-xs text-gray-500">
        {cur.days_left} days left. Each target met pays {dollars(cur.bonus_per_target)}; all three add a point of prestige.
      </p>
      <ul className="space-y-1 text-sm">
        {cur.targets.map(t => {
          const m = mark(t);
          return (
            <li key={t.key} className="flex justify-between gap-3" data-testid={`target-${t.key}`}>
              <span className="text-gray-200">{targetLine(t)}</span>
              <span className={`shrink-0 text-xs ${m.className}`}>{m.text}</span>
            </li>
          );
        })}
      </ul>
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
