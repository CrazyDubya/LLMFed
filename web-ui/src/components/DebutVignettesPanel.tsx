import { useCallback, useEffect, useState } from 'react';
import { api, type VignetteListing } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { SectionHeading } from './ui';

interface DebutVignettesPanelProps {
  federationId: string;
  /** Changes when the day moves on, so the runs are read again. */
  dayKey?: string | null;
}

const button = 'px-2 py-1 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';

/** Vignettes that build anticipation for a new signing before their first match. */
export default function DebutVignettesPanel({ federationId, dayKey }: DebutVignettesPanelProps) {
  const [view, setView] = useState<VignetteListing | null>(null);
  const [pick, setPick] = useState('');
  const [weeks, setWeeks] = useState(3);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback((signal?: AbortSignal) => {
    api.getVignettes(federationId, signal)
      .then(data => { if (!signal?.aborted && data && Array.isArray(data.runs)) setView(data); })
      .catch(e => { if (!signal?.aborted) setError(getErrorMessage(e)); });
  }, [federationId]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load, dayKey]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError('');
    try {
      await fn();
      setPick('');
      load();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  if (!view) return error ? <p className="text-sm text-red-400" role="alert">{error}</p> : null;
  const running = view.runs.filter(r => r.status === 'running');
  const past = view.runs.filter(r => r.status !== 'running').slice(0, 5);
  if (!running.length && !past.length && !view.eligible.length) return null;
  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="vignettes-heading">
      <SectionHeading id="vignettes-heading" className="text-sm font-semibold text-amber-300">Debut vignettes</SectionHeading>
      <p className="text-xs text-gray-500">
        Each TV show or PPV airs one vignette and builds anticipation. The bigger it is when they debut, the bigger the pop.
        Drag it out past the planned weeks and the crowd cools.
      </p>
      {error && <p className="text-xs text-red-400" role="alert">{error}</p>}
      {running.map(r => (
        <div key={r.id} className="flex flex-wrap items-center gap-2 text-sm" data-testid="vignette-run">
          <span className="text-gray-100">{r.wrestler}</span>
          <span className="text-gray-400">{r.aired} of {r.weeks} aired, anticipation {r.anticipation}</span>
          {r.overdue && <span className="text-xs text-red-400">overdue: debut them soon</span>}
          {r.debut_pop_now > 0 && <span className="text-xs text-green-400">debut now: +{r.debut_pop_now} popularity</span>}
          <button type="button" className={button} disabled={busy} onClick={() => act(() => api.cancelVignettes(r.id))}>
            Call off
          </button>
        </div>
      ))}
      {view.eligible.length > 0 && (
        <div className="flex flex-wrap items-end gap-2">
          <label className="text-xs text-gray-400">
            New face
            <select className="ml-1 bg-surface border border-gray-700 rounded p-1 text-sm text-white" value={pick}
              onChange={e => setPick(e.target.value)}>
              <option value="">Pick someone</option>
              {view.eligible.map(e => <option key={e.wrestler_id} value={e.wrestler_id}>{e.name}</option>)}
            </select>
          </label>
          <label className="text-xs text-gray-400">
            Weeks
            <select className="ml-1 bg-surface border border-gray-700 rounded p-1 text-sm text-white" value={weeks}
              onChange={e => setWeeks(Number(e.target.value))}>
              {Array.from({ length: view.weeks[1] - view.weeks[0] + 1 }, (_, i) => view.weeks[0] + i)
                .map(n => <option key={n} value={n}>{n}</option>)}
            </select>
          </label>
          <button type="button" className={button} disabled={busy || !pick}
            onClick={() => act(() => api.startVignettes(federationId, pick, weeks))}>
            Start vignettes
          </button>
        </div>
      )}
      {past.length > 0 && (
        <ul className="border-t border-gray-800 pt-2 text-xs text-gray-400 space-y-0.5" aria-label="Past vignettes">
          {past.map(r => (
            <li key={r.id}>
              {r.wrestler}: {r.status === 'debuted'
                ? `debuted ${r.ended_on} after ${r.aired} vignettes${r.pop_gain ? ` (+${r.pop_gain} popularity)` : ''}`
                : `called off ${r.ended_on ?? ''}`.trim()}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
