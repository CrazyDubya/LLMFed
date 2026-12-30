import { useEffect, useState } from 'react';
import { api, type WorldHistory } from '../api/client';
import { isWorldHistory } from '../utils/history';
import { SectionHeading } from './ui';

interface HistoryPanelProps {
  worldId: string;
}

/** The world's past: title lineages, retired legends, the Hall of Fame and the great feuds. */
export default function HistoryPanel({ worldId }: HistoryPanelProps) {
  const [history, setHistory] = useState<WorldHistory | null>(null);
  const [open, setOpen] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getWorldHistory(worldId, controller.signal)
      .then(data => {
        if (!controller.signal.aborted) setHistory(isWorldHistory(data) ? data : null);
      })
      .catch(() => {
        if (!controller.signal.aborted) setHistory(null);
      });
    return () => controller.abort();
  }, [worldId]);

  if (!history || !history.summary) return null;
  const { summary } = history;

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="history-heading">
      <div>
        <SectionHeading as="h2" variant="panel" id="history-heading" className="text-sm font-semibold text-amber-300">History since {summary.from}</SectionHeading>
        <p className="text-xs text-gray-500">
          {summary.years} years, {summary.reigns} title reigns, {summary.legends} retired legends.
        </p>
      </div>

      <div className="space-y-2">
        {history.lineages.map(lin => (
          <div key={lin.championship_id}>
            <button type="button" aria-expanded={open === lin.championship_id}
              onClick={() => setOpen(open === lin.championship_id ? null : lin.championship_id)}
              className="text-xs text-gray-200 font-semibold hover:text-amber-300">
              {lin.name} ({lin.reigns} reigns)
            </button>
            {open === lin.championship_id && (
              <ol className="mt-1 space-y-0.5">
                {lin.recent.map(r => (
                  <li key={`${r.wrestler_id}-${r.start}`} className="text-[11px] text-gray-400">
                    <span className="text-gray-200">{r.name}</span>, {r.start} to {r.end ?? 'now'}
                    {r.days !== null && <span className="text-gray-500"> ({r.days} days)</span>}
                  </li>
                ))}
              </ol>
            )}
          </div>
        ))}
      </div>

      {history.hall_of_fame.length > 0 && (
        <div>
          <SectionHeading as="h3" variant="panel" className="text-xs text-gray-400 font-semibold">Hall of Fame</SectionHeading>
          <p className="text-[11px] text-gray-300">
            {history.hall_of_fame.slice(0, 8).map(h => `${h.name} (${h.date.slice(0, 4)})`).join(', ')}
          </p>
        </div>
      )}

      {history.veterans.length > 0 && (
        <div>
          <SectionHeading as="h3" variant="panel" className="text-xs text-gray-400 font-semibold">Most decorated on today's rosters</SectionHeading>
          <p className="text-[11px] text-gray-300">
            {history.veterans.slice(0, 5).map(v => `${v.name} (${v.reigns} reigns)`).join(', ')}
          </p>
        </div>
      )}

      {history.feuds.length > 0 && (
        <div>
          <SectionHeading as="h3" variant="panel" className="text-xs text-gray-400 font-semibold">Great feuds</SectionHeading>
          <ul className="space-y-0.5">
            {history.feuds.slice(0, 5).map(f => (
              <li key={`${f.date}-${f.text}`} className="text-[11px] text-gray-400">{f.text}</li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
