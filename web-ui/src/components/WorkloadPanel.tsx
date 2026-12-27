import { useEffect, useState } from 'react';
import { api, type Workload, type WorkloadRow } from '../api/client';

interface WorkloadPanelProps {
  federationId: string;
  dayKey?: string | null;
}

const SHOWN = 8;

function warningText(r: WorkloadRow, perWeek: number): string {
  return r.warnings.map(w => (w === 'overworked'
    ? `${r.matches_this_week} matches this week (conditioning drops at ${perWeek})`
    : `worn down, injury risk ×${r.injury_risk.toFixed(1)} when booked`)).join('; ');
}

/** Matches and minutes over the last 30 days, with the wrestlers at risk first. */
export default function WorkloadPanel({ federationId, dayKey }: WorkloadPanelProps) {
  const [view, setView] = useState<Workload | null>(null);
  const [all, setAll] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.getWorkload(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.wrestlers)) setView(data); })
      .catch(() => { /* the roster works without this */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view || view.wrestlers.length === 0) return null;
  const flagged = view.wrestlers.filter(r => r.warnings.length > 0);
  const rows = all ? view.wrestlers : view.wrestlers.slice(0, SHOWN);
  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="workload-heading">
      <h3 id="workload-heading" className="text-sm font-semibold text-amber-300">Workload</h3>
      <p className="text-xs text-gray-400" data-testid="workload-summary">
        {flagged.length === 0
          ? `Nobody is overworked or worn down. Last ${view.window_days} days below.`
          : `${flagged.length} ${flagged.length === 1 ? 'wrestler needs' : 'wrestlers need'} a lighter load.`}
      </p>
      <table className="w-full text-sm">
        <caption className="sr-only">Matches and minutes in the last {view.window_days} days</caption>
        <thead>
          <tr className="text-left text-xs text-gray-500">
            <th scope="col" className="font-normal">Wrestler</th>
            <th scope="col" className="font-normal text-right">Matches</th>
            <th scope="col" className="font-normal text-right">Minutes</th>
            <th scope="col" className="font-normal text-right">Condition</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(r => (
            <tr key={r.wrestler_id} data-testid="workload-row" className="border-t border-gray-800 align-top">
              <td className="py-1">
                <span className="text-gray-100">{r.name}</span>
                {r.injured && <span className="ml-1 text-xs text-gray-500">(injured)</span>}
                {r.warnings.length > 0 && (
                  <span className="block text-xs text-amber-400">{warningText(r, view.overwork_per_week)}</span>
                )}
              </td>
              <td className="py-1 text-right text-gray-300">{r.matches}</td>
              <td className="py-1 text-right text-gray-300">{r.minutes}</td>
              <td className="py-1 text-right text-gray-300">{r.condition ?? '–'}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {view.wrestlers.length > SHOWN && (
        <button type="button" className="text-xs text-gray-400 hover:text-gray-200" onClick={() => setAll(v => !v)}>
          {all ? 'Show fewer' : `Show all ${view.wrestlers.length}`}
        </button>
      )}
    </section>
  );
}
