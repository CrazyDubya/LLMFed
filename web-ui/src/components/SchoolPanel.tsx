import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type SchoolProspect, type SchoolView } from '../api/client';
import { formatDollars } from '../utils/currency';
import { getErrorMessage } from '../utils/errors';
import { isSchoolView } from '../utils/school';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

interface SchoolPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the school is read again. */
  dayKey?: string | null;
}

function Prospect({ p, children }: { p: SchoolProspect; children?: React.ReactNode }) {
  return (
    <li className="text-xs border border-gray-800 rounded p-2 space-y-1">
      <div className="flex justify-between gap-2">
        <span className="text-gray-100 font-semibold">{p.name}, {p.age}</span>
        <span className="text-gray-400">ceiling {p.report[0]} to {p.report[1]}</span>
      </div>
      <p className="text-[11px] text-gray-500">
        {p.region} · ring {p.ring} · psychology {p.psychology}
        {p.status === 'enrolled' && <> · week {p.weeks}</>}
        {p.hurt_weeks > 0 && <> · hurt</>}
      </p>
      {p.last_report && <p className="text-[11px] text-gray-400">{p.last_report}</p>}
      {children && <div className="flex gap-2">{children}</div>}
    </li>
  );
}

const button = 'px-2 py-0.5 rounded border border-gray-700 text-[11px] text-gray-200 hover:border-amber-500 disabled:opacity-40';

/** Your wrestling school: scout the indies, train prospects, call up the ones who are ready. */
export default function SchoolPanel({ worldId, dayKey }: SchoolPanelProps) {
  const queryClient = useQueryClient();
  const [region, setRegion] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const queryKey = ['school', worldId, dayKey ?? null] as const;
  const { data: view = null } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getSchool(worldId, signal);
      return isSchoolView(data) ? data : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  if (!view) return null;

  const act = async (fn: () => Promise<SchoolView>) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const data = await fn();
      if (isSchoolView(data)) queryClient.setQueryData<SchoolView | null>(queryKey, data);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const s = view.school;
  const pickedRegion = region || view.regions[0]?.key || '';
  const next = s ? view.levels.find(l => l.level === s.level + 1) : view.levels[0];

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="school-heading">
      <div>
        <h3 id="school-heading" className="text-sm font-semibold text-amber-300">Wrestling school</h3>
        <p className="text-xs text-gray-500">Budget {formatDollars(view.budget)}</p>
      </div>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {!s && next && (
        <div className="space-y-1">
          <p className="text-xs text-gray-300">
            Scout raw prospects on the indies and train them until they're ready for your roster.
          </p>
          <button type="button" className={button} disabled={busy} onClick={() => act(() => api.openSchool(worldId))}>
            Open a school ({formatDollars(next.cost)}, then {formatDollars(next.weekly)} a week)
          </button>
        </div>
      )}

      {s && (
        <>
          <p className="text-xs text-gray-300">
            {s.label}: {view.enrolled.length} of {s.slots} places, {formatDollars(s.weekly)} a week, {s.graduates} called up.
            {' '}Ready means {view.ready_rule.weeks} weeks and ring work above {view.ready_rule.ring}.
          </p>
          <div className="flex flex-wrap gap-2 items-center">
            {next && (
              <button type="button" className={button} disabled={busy}
                onClick={() => act(() => api.upgradeSchool(worldId))}>
                Upgrade to {next.label} ({formatDollars(next.cost)})
              </button>
            )}
            <label className="text-[11px] text-gray-400 flex items-center gap-1">
              Head coach
              <select value={s.coach?.id ?? ''} disabled={busy}
                onChange={e => act(() => api.setSchoolCoach(worldId, e.target.value || null))}
                className="bg-surface border border-gray-700 rounded text-[11px] text-gray-200">
                <option value="">None</option>
                {view.coaches.map(c => (
                  <option key={c.id} value={c.id}>{c.name}{c.retired ? ' (legend)' : ''}</option>
                ))}
              </select>
            </label>
          </div>

          <div className="flex flex-wrap gap-2 items-center">
            <label className="text-[11px] text-gray-400 flex items-center gap-1">
              Scout
              <select value={pickedRegion} onChange={e => setRegion(e.target.value)}
                className="bg-surface border border-gray-700 rounded text-[11px] text-gray-200">
                {view.regions.map(r => <option key={r.key} value={r.key}>{r.label}</option>)}
              </select>
            </label>
            {view.scouting.map(o => (
              <button key={o.key} type="button" className={button} disabled={busy}
                onClick={() => act(() => api.scoutProspects(worldId, pickedRegion, o.key))}>
                {o.label} ({formatDollars(o.cost)})
              </button>
            ))}
          </div>

          {view.enrolled.length > 0 && (
            <div>
              <SectionHeading as="h3" variant="panel" className="text-xs text-gray-400 font-semibold mb-1">In training</SectionHeading>
              <ul className="space-y-1">
                {view.enrolled.map(p => (
                  <Prospect key={p.id} p={p}>
                    <button type="button" className={button} disabled={busy || !p.ready}
                      title={p.ready ? undefined : 'Not ready yet'}
                      onClick={() => act(() => api.callUpTrainee(worldId, p.id))}>Call up</button>
                    <button type="button" className={button} disabled={busy}
                      onClick={() => act(() => api.releaseTrainee(worldId, p.id))}>Release</button>
                  </Prospect>
                ))}
              </ul>
            </div>
          )}

          {view.scouted.length > 0 && (
            <div>
              <SectionHeading as="h3" variant="panel" className="text-xs text-gray-400 font-semibold mb-1">Scouting reports</SectionHeading>
              <ul className="space-y-1">
                {view.scouted.map(p => (
                  <Prospect key={p.id} p={p}>
                    <button type="button" className={button} disabled={busy}
                      onClick={() => act(() => api.enrollTrainee(worldId, p.id))}>Enroll</button>
                    <button type="button" className={button} disabled={busy}
                      onClick={() => act(() => api.releaseTrainee(worldId, p.id))}>Pass</button>
                    {p.expires && <span className="text-[11px] text-gray-500">signs elsewhere after {p.expires}</span>}
                  </Prospect>
                ))}
              </ul>
            </div>
          )}

          {view.alumni.length > 0 && (
            <p className="text-[11px] text-gray-400">
              Called up: {view.alumni.map(p => p.name).join(', ')}
            </p>
          )}
        </>
      )}
    </section>
  );
}
