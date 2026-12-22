import { useEffect, useState } from 'react';
import { api, type RefereeRoster } from '../api/client';

interface RefereesPanelProps {
  federationId: string;
  dayKey?: string | null;
}

/** The promotion's referees and the kind of referee each one is. */
export default function RefereesPanel({ federationId, dayKey }: RefereesPanelProps) {
  const [view, setView] = useState<RefereeRoster | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getReferees(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.referees)) setView(data); })
      .catch(() => { /* the roster works without this */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view || view.referees.length === 0) return null;
  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="referees-heading">
      <h3 id="referees-heading" className="text-sm font-semibold text-amber-300">Referees</h3>
      <ul className="text-sm space-y-1">
        {view.referees.filter(r => r.active).map(r => (
          <li key={r.id} className="flex justify-between gap-2" data-testid="referee-row">
            <span className="text-gray-100">{r.name}</span>
            <span className="text-xs text-gray-400">{r.label} · {r.matches} {r.matches === 1 ? 'match' : 'matches'}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
