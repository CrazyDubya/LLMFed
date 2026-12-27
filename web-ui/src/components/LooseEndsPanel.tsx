import { useEffect, useState } from 'react';
import { api, type LooseEnds } from '../api/client';

const LABELS = { unanswered: 'No answer', feud: 'Feud stopped', promise: 'Promise', briefcase: 'Briefcase', vacant: 'Vacant belt' };

const waited = (days: number) => days < 14 ? `${days} days` : `${Math.floor(days / 7)} weeks`;

/** The stories the crowd is still waiting on, longest wait first. */
export default function LooseEndsPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [view, setView] = useState<LooseEnds | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getLooseEnds(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.items)) setView(data); })
      .catch(() => { /* storylines still work without it */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view || view.items.length === 0) return null;
  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="loose-ends-heading">
      <h3 id="loose-ends-heading" className="text-sm font-semibold text-amber-300">Loose ends</h3>
      <p className="text-xs text-gray-400">What the crowd is still waiting for. After three months they forget.</p>
      <ul className="divide-y divide-gray-800 text-sm text-gray-200">
        {view.items.map(item => (
          <li key={`${item.kind}-${item.text}`} className="py-2">
            <span className="mr-2 rounded bg-gray-800 px-2 py-0.5 text-xs text-gray-300">{LABELS[item.kind]}</span>
            {item.text}
            <span className="block text-xs text-gray-500">
              {item.booked ? `Settled if ${item.booked} goes ahead.` : `Waiting ${waited(item.days)}.`}
            </span>
          </li>
        ))}
      </ul>
      {view.more > 0 && <p className="text-xs text-gray-500">And {view.more} more.</p>}
    </section>
  );
}
