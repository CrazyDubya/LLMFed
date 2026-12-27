import { useCallback, useEffect, useState } from 'react';
import { api, type TeamNames } from '../api/client';
import { getErrorMessage } from '../utils/errors';

interface TeamNamesPanelProps {
  federationId: string;
  dayKey?: string | null;
}

const button = 'px-2 py-1 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';

/** Your tag teams, with three name ideas each and a box for your own. */
export default function TeamNamesPanel({ federationId, dayKey }: TeamNamesPanelProps) {
  const [view, setView] = useState<TeamNames | null>(null);
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const load = useCallback((signal?: AbortSignal) => {
    api.getTeamNames(federationId, signal)
      .then(data => { if (!signal?.aborted && data && Array.isArray(data.teams)) setView(data); })
      .catch(() => { /* the titles tab works without this */ });
  }, [federationId]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load, dayKey]);

  const rename = async (teamId: string, name: string) => {
    setBusy(true);
    setError('');
    try {
      await api.renameTeam(federationId, teamId, name);
      setDrafts(d => ({ ...d, [teamId]: '' }));
      load();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  if (!view || view.teams.length === 0) return null;
  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-3" aria-labelledby="team-names-heading">
      <h3 id="team-names-heading" className="text-sm font-semibold text-amber-300">Team names</h3>
      {error && <p className="text-xs text-red-400" role="alert">{error}</p>}
      {view.teams.map(t => (
        <div key={t.team_id} className="space-y-1" data-testid="team-name-row">
          <p className="text-sm text-gray-100">{t.name} <span className="text-xs text-gray-500">({t.partners.join(' & ')})</span></p>
          <div className="flex flex-wrap gap-1">
            {t.suggestions.map(s => (
              <button key={s} type="button" className={button} disabled={busy} onClick={() => rename(t.team_id, s)}>
                {s}
              </button>
            ))}
          </div>
          <div className="flex gap-1">
            <input aria-label={`New name for ${t.name}`} value={drafts[t.team_id] ?? ''} maxLength={60}
              onChange={e => setDrafts(d => ({ ...d, [t.team_id]: e.target.value }))}
              className="flex-1 bg-surface border border-gray-700 rounded p-1 text-sm text-white" />
            <button type="button" className={button} disabled={busy || (drafts[t.team_id] ?? '').trim().length < 3}
              onClick={() => rename(t.team_id, drafts[t.team_id] ?? '')}>
              Rename
            </button>
          </div>
        </div>
      ))}
    </section>
  );
}
