import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type SecondCareers } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';

/** Life after the ring: the retired who'd come back to you in another job, and those who did. */
export default function SecondCareersPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [data, setData] = useState<SecondCareers | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getSecondCareers(federationId, controller.signal)
      .then(found => { if (!controller.signal.aborted && Array.isArray(found?.asking)) setData(found); })
      .catch(() => { /* nobody to show */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!data || (data.asking.length === 0 && data.working.length === 0)) return null;
  const answer = async (id: string, job: string | null) => {
    setBusy(true);
    setError('');
    try {
      setData(await api.answerSecondCareer(federationId, id, job));
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="second-careers" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <h3 id="second-careers" className="font-medium text-white">Life after the ring</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {data.asking.map(a => (
        <div key={a.id} className="space-y-2 rounded bg-surface p-3">
          <p><Link to={`/wrestlers/${a.id}`} className="text-gray-200 hover:underline">{a.name}</Link> misses it and would come back. They'd like to hear by {a.answer_by}.</p>
          <div className="flex flex-wrap gap-2">
            {a.jobs.map(j => (
              <button key={j.id} type="button" className={button} disabled={busy} onClick={() => void answer(a.id, j.id)}
                aria-label={`Bring ${a.name} back as ${j.label}`}>As {j.label}</button>
            ))}
            <button type="button" className={button} disabled={busy} onClick={() => void answer(a.id, null)} aria-label={`Say no to ${a.name}`}>Say no</button>
          </div>
        </div>
      ))}
      {data.working.length > 0 && (
        <ul className="space-y-0.5 text-xs text-gray-400">
          {data.working.map(w => <li key={w.id}><Link to={`/wrestlers/${w.id}`} className="text-gray-300 hover:underline">{w.name}</Link>, {w.job} since {w.since}</li>)}
        </ul>
      )}
    </section>
  );
}
