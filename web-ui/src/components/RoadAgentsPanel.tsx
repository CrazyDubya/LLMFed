import { useEffect, useState } from 'react';
import { api, type RoadAgent, type RoadAgents } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-0.5 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';

function About({ agent }: { agent: RoadAgent }) {
  return (
    <span className="flex-1 min-w-48 text-gray-200">{agent.name}
      <span className="block text-xs text-gray-400">{agent.label}, best for {agent.suits}. Adds up to {agent.worth} of a star.</span>
    </span>
  );
}

/** Road agents on the card builder: who lays out which match, and who else would take the job. */
export default function RoadAgentsPanel({ federationId, showId, cardKey }: { federationId: string; showId: string; cardKey: string }) {
  const [data, setData] = useState<RoadAgents | null>(null);
  const [hiring, setHiring] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getRoadAgents(federationId, showId, controller.signal)
      .then(found => { if (!controller.signal.aborted && Array.isArray(found?.agents)) setData(found); })
      .catch(() => { /* the card works without them */ });
    return () => controller.abort();
  }, [federationId, showId, cardKey]);

  if (!data || (data.agents.length === 0 && data.candidates.length === 0)) return null;
  const act = async (fn: () => Promise<RoadAgents>) => {
    setBusy(true);
    setError('');
    try {
      setData(await fn());
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="road-agents" className="mt-4 rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <h3 id="road-agents" className="font-medium text-white">Road agents</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {data.agents.length === 0
        ? <p className="text-xs text-gray-400">An old hand who lays out a match makes it better. You can have {data.most}, at ${data.wage} a week each.</p>
        : (
          <ul className="space-y-1">
            {data.agents.map(a => (
              <li key={a.id} className="flex flex-wrap items-center gap-2">
                <About agent={a} />
                <button type="button" className={button} disabled={busy} aria-label={`Let ${a.name} go`}
                  onClick={() => void act(() => api.letRoadAgentGo(federationId, showId, a.id))}>Let go</button>
              </li>
            ))}
          </ul>
        )}
      {data.agents.length > 0 && data.matches.map(m => (
        <label key={m.match_id} className="flex flex-wrap items-center gap-2 text-xs text-gray-400">
          <span className="flex-1 min-w-40">{m.names.join(' vs ')}</span>
          <select value={m.agent_id ?? ''} disabled={busy} aria-label={`Who lays out ${m.names.join(' vs ')}`}
            onChange={e => void act(() => api.assignRoadAgent(showId, m.match_id, e.target.value || null))}
            className="rounded border border-gray-700 bg-surface p-1 text-gray-200">
            <option value="">Nobody</option>
            {data.agents.map(a => <option key={a.id} value={a.id}>{a.name}{m.suited.includes(a.id) ? ' (their kind of match)' : ''}</option>)}
          </select>
        </label>
      ))}
      {data.agents.length < data.most && data.candidates.length > 0 && (
        <div className="space-y-1">
          <button type="button" className={button} aria-expanded={hiring} onClick={() => setHiring(!hiring)}>
            {hiring ? 'Not now' : 'Who wants the job?'}
          </button>
          {hiring && (
            <ul className="space-y-1">
              {data.candidates.map(a => (
                <li key={a.id} className="flex flex-wrap items-center gap-2">
                  <About agent={a} />
                  <button type="button" className={button} disabled={busy} aria-label={`Hire ${a.name}`}
                    onClick={() => void act(() => api.hireRoadAgent(federationId, showId, a.id))}>Hire</button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </section>
  );
}
