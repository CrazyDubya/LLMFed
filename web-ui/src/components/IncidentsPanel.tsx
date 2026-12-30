import { SectionHeading } from './ui';
import { useCallback, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type IncidentResponseKind } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { closedLine, responseHint, responseLabel, whoLine } from '../utils/incidents';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';
import { Button } from './ui';

const panelClass = 'bg-inset border border-gray-800 rounded-lg p-4';

interface IncidentsPanelProps {
  federationId: string;
  dayKey?: string;
}

/** Trouble in the locker room: a fight, a missed show, a prank, a refusal. Yours to handle. */
export default function IncidentsPanel({ federationId, dayKey }: IncidentsPanelProps) {
  const queryClient = useQueryClient();
  const [actionError, setActionError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [weeks, setWeeks] = useState<Record<string, number>>({});
  const inFlight = useRef(false);

  const queryKey = useMemo(
    () => ['federation-incidents', federationId, dayKey ?? null] as const,
    [federationId, dayKey],
  );
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => api.getFederationIncidents(federationId, signal),
    ...DAY_QUERY_OPTIONS,
  });

  const respond = useCallback(async (incidentId: string, response: IncidentResponseKind, w?: number) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(`${incidentId}-${response}`);
    setActionError(null);
    try {
      await api.respondToIncident(incidentId, response, w);
      queryClient.setQueryData(queryKey, await api.getFederationIncidents(federationId));
    } catch (err) {
      setActionError(getErrorMessage(err));
    } finally {
      inFlight.current = false;
      setBusy(null);
    }
  }, [federationId, queryClient, queryKey]);

  const view = query.data ?? null;
  const error = actionError ?? (query.isError ? getErrorMessage(query.error) : null);

  if (!view) return error ? <p role="alert" className="text-xs text-red-400">{error}</p> : null;
  const open = Array.isArray(view.open) ? view.open : [];
  const recent = Array.isArray(view.recent) ? view.recent : [];
  if (!view.enabled && open.length === 0 && recent.length === 0) return null;

  const [minWeeks, maxWeeks] = Array.isArray(view.suspend_weeks) ? view.suspend_weeks : [1, 4];
  const weekOptions = Array.from({ length: maxWeeks - minWeeks + 1 }, (_, i) => minWeeks + i);

  return (
    <section aria-label="Locker room incidents" className={panelClass} data-testid="incidents-panel">
      <SectionHeading as="h2" variant="panel" className="text-sm font-semibold text-gray-300 mb-2">Locker room</SectionHeading>
      {error && <p role="alert" className="mb-2 text-xs text-red-400">{error}</p>}

      {open.length === 0 ? (
        <p className="text-xs text-gray-500">Nothing needs you backstage.</p>
      ) : (
        <ul className="space-y-3">
          {open.map(incident => {
            const w = weeks[incident.id] ?? 2;
            return (
              <li key={incident.id} className="rounded border border-amber-800/60 p-2 text-xs text-gray-300">
                <p className="font-semibold text-amber-300">{incident.label}: {whoLine(incident)}</p>
                <p className="mt-0.5">{incident.summary}</p>
                {incident.ignored_on && (
                  <p className="mt-0.5 text-gray-500">If nothing is done by {incident.ignored_on}, the room will notice.</p>
                )}
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  {(incident.responses ?? []).map(response => (
                    response === 'suspend' ? (
                      <span key={response} className="flex items-center gap-1">
                        <Button size="sm" variant="secondary" title={responseHint(response)} disabled={busy !== null}
                          onClick={() => respond(incident.id, response, w)}>
                          Suspend
                        </Button>
                        <select aria-label="Weeks suspended" value={w} className="rounded bg-gray-900 px-1"
                          onChange={e => setWeeks({ ...weeks, [incident.id]: Number(e.target.value) })}>
                          {weekOptions.map(n => <option key={n} value={n}>{n} wk</option>)}
                        </select>
                      </span>
                    ) : (
                      <Button key={response} size="sm" variant="secondary" title={responseHint(response)}
                        disabled={busy !== null} onClick={() => respond(incident.id, response)}>
                        {responseLabel(incident, response)}
                      </Button>
                    )
                  ))}
                </div>
              </li>
            );
          })}
        </ul>
      )}

      {recent.length > 0 && (
        <details className="mt-3 text-xs">
          <summary className="cursor-pointer text-gray-400">Handled lately ({recent.length})</summary>
          <ul className="mt-1 space-y-0.5 text-gray-400">
            {recent.map(incident => (
              <li key={incident.id}>
                <span className="text-gray-500">{incident.handled_on}</span> {incident.label}, {whoLine(incident)}:{' '}
                {closedLine(incident)}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
