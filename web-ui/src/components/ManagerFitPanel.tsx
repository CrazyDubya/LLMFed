import { useEffect, useState } from 'react';
import { api, type ManagerFit, type ManagerFitPair } from '../api/client';

interface ManagerFitPanelProps {
  worldId: string;
  federationId: string;
  dayKey?: string | null;
  onAssigned?: () => void;
}

function why(p: ManagerFitPair): string {
  const bits: string[] = [];
  if (p.gap > 0) bits.push(`talks ${p.gap} points better`);
  if (p.alignment_points === 30) bits.push('same alignment');
  else if (p.alignment_points === 0) bits.push('alignments clash');
  if (p.archetype_points >= 16) bits.push('styles suit');
  return bits.join(', ');
}

/** The three best manager pairings for wrestlers who have no manager yet. */
export default function ManagerFitPanel({ worldId, federationId, dayKey, onAssigned }: ManagerFitPanelProps) {
  const [view, setView] = useState<ManagerFit | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    api.getManagerFit(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.top)) setView(data); })
      .catch(() => { /* the roster works without suggestions */ });
    return () => controller.abort();
  }, [federationId, dayKey, reload]);

  if (!view || view.top.length === 0) return null;

  async function assign(p: ManagerFitPair) {
    const key = `${p.manager_id}:${p.wrestler_id}`;
    setBusy(key);
    setError(null);
    try {
      await api.assignManager(worldId, { manager_id: p.manager_id, client_wrestler_id: p.wrestler_id });
      setReload(n => n + 1);
      onAssigned?.();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Could not assign the manager');
    } finally {
      setBusy(null);
    }
  }

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="manager-fit-heading">
      <h3 id="manager-fit-heading" className="text-sm font-semibold text-amber-300">Manager fit</h3>
      <ul className="space-y-2">
        {view.top.map(p => {
          const key = `${p.manager_id}:${p.wrestler_id}`;
          return (
            <li key={key} className="flex items-center justify-between gap-2 text-sm" data-testid="manager-fit-row">
              <span>
                <span className="text-gray-100">{p.manager_name} with {p.wrestler_name}</span>
                <span className="text-xs text-gray-500"> · {p.score}/100{why(p) ? ` · ${why(p)}` : ''}</span>
              </span>
              <button type="button" className="text-xs px-2 py-1 rounded bg-gray-800 hover:bg-gray-700 text-gray-100 disabled:opacity-50"
                disabled={busy !== null} onClick={() => assign(p)} aria-label={`Assign ${p.manager_name} to ${p.wrestler_name}`}>
                {busy === key ? 'Assigning…' : 'Assign'}
              </button>
            </li>
          );
        })}
      </ul>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
