import { useEffect, useState } from 'react';
import { api, type CareerSoFar as Career } from '../api/client';
import ProvenanceBadge from './ProvenanceBadge';

function recordText({ wins, losses, draws }: Career['record']) {
  return draws ? `${wins}-${losses}-${draws}` : `${wins}-${losses}`;
}

/**
 * What the wrestler remembers of their career: all-time record, a line per
 * year, and the last twelve months. Memories are written on the 1st of each
 * game month, but the all-time record changes with every match, so this
 * reloads each game day (whenever `dayKey` changes).
 */
export default function CareerSoFar({ wrestlerId, dayKey }: { wrestlerId: string; dayKey?: string | null }) {
  const [career, setCareer] = useState<Career | 'error' | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    api.getWrestlerCareer(wrestlerId, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        setCareer(data && Array.isArray(data.years) && Array.isArray(data.months) ? data : 'error');
      })
      .catch(() => { if (!controller.signal.aborted) setCareer('error'); });
    return () => controller.abort();
  }, [wrestlerId, dayKey]);

  return (
    <section aria-labelledby="career-so-far" className="mt-6 border-t border-gray-800 pt-5">
      <h3 id="career-so-far" className="text-white font-medium mb-3">Career so far</h3>
      {career === null && <p role="status" className="text-sm text-gray-400">Looking back…</p>}
      {career === 'error' && <p role="status" className="text-sm text-gray-400">Your career history is unavailable right now.</p>}
      {career !== null && career !== 'error' && (
        <>
          {career.record.matches > 0 && (
            <p className="mb-3 text-sm text-gray-400">
              All-time record: <span className="font-semibold tabular-nums text-amber-400">{recordText(career.record)}</span>
              {' '}in {career.record.matches} {career.record.matches === 1 ? 'match' : 'matches'}
              {career.record.draws > 0 && <span className="text-gray-500"> (wins, losses, draws)</span>}
            </p>
          )}
          {career.years.length === 0 && career.months.length === 0 ? (
            <p className="text-sm text-gray-400">Nothing to look back on yet. Each month is written up on the 1st.</p>
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {career.years.length > 0 && (
                <div>
                  <h4 className="mb-2 text-xs uppercase tracking-wide text-gray-500">By year</h4>
                  <ul className="space-y-2">
                    {career.years.map(year => (
                      <li key={year.id} className="rounded bg-surface px-4 py-3 text-sm">
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-semibold text-gray-200">{year.label}</span>
                          <ProvenanceBadge source={year.source} />
                        </div>
                        <p className="mt-1 text-gray-300">{year.summary}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
              {career.months.length > 0 && (
                <div>
                  <h4 className="mb-2 text-xs uppercase tracking-wide text-gray-500">Recent months</h4>
                  <ul className="space-y-2">
                    {career.months.map(m => (
                      <li key={m.id} className="border-l-2 border-amber-700/60 pl-3 text-sm">
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs text-gray-500">{m.label}</span>
                          <ProvenanceBadge source={m.source} />
                        </div>
                        <p className="text-gray-300">{m.summary}</p>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
