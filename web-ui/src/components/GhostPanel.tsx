import { useEffect, useState } from 'react';
import { api, type GhostRace, type GhostScore } from '../api/client';

interface GhostPanelProps {
  federationId: string;
  dayKey?: string | null;
}

const money = (n: number | null) => n == null ? '–' : `${n < 0 ? '-' : ''}$${Math.abs(Math.round(n)).toLocaleString('en-US')}`;
const stars = (n: number | null) => n == null ? '–' : `${n.toFixed(2)}★`;

const MEASURES: { key: keyof GhostScore; label: string; show: (n: number | null) => string }[] = [
  { key: 'crowd', label: 'Fans through the door', show: n => (n ?? 0).toLocaleString('en-US') },
  { key: 'rating', label: 'Average show', show: stars },
  { key: 'money', label: 'Money', show: money },
];

function lead(you: number | null, them: number | null): { text: string; className: string } {
  if (you == null || them == null || you === them) return { text: 'level', className: 'text-gray-400' };
  return you > them ? { text: 'ahead', className: 'text-green-400' } : { text: 'behind', className: 'text-red-400' };
}

/** This run beside your last one, after a rewind or in a branch: crowd, ratings and money, week by week. */
export default function GhostPanel({ federationId, dayKey }: GhostPanelProps) {
  const [race, setRace] = useState<GhostRace | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getGhost(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.weeks)) setRace(data); })
      .catch(() => { /* the business tab still works without the race */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!race?.ghost) return null;
  const { ghost, you, them } = race;
  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="ghost-heading">
      <h3 id="ghost-heading" className="text-sm font-semibold text-amber-300">Racing your last run</h3>
      <p className="text-xs text-gray-400">
        {ghost.world_name ? `Against ${ghost.world_name}` : 'Against the days you rewound'}, from {ghost.started_on} to {ghost.ended_on}.
        {ghost.finished && ' You have gone further than it did.'}
      </p>
      {!you || !them ? (
        <p className="text-xs text-gray-500">
          {ghost.weeks === 0 ? 'It has no settled week yet to race against.' : 'The race starts once your first week is settled.'}
        </p>
      ) : (
        <>
          <ul className="grid gap-2 sm:grid-cols-3 text-sm" aria-label="Where you stand">
            {MEASURES.map(m => {
              const l = lead(you[m.key], them[m.key]);
              return (
                <li key={m.key} className="rounded border border-gray-800 p-2" data-testid={`ghost-${m.key}`}>
                  <p className="text-xs text-gray-400">{m.label} <span className={l.className}>{l.text}</span></p>
                  <p className="text-gray-100">{m.show(you[m.key])} <span className="text-xs text-gray-500">then {m.show(them[m.key])}</span></p>
                </li>
              );
            })}
          </ul>
          <details>
            <summary className="cursor-pointer text-xs text-gray-400">Week by week</summary>
            <table className="mt-2 w-full text-xs text-gray-300">
              <thead className="text-gray-500">
                <tr>
                  <th className="text-left">Week to</th>
                  <th className="text-right">Fans</th><th className="text-right">then</th>
                  <th className="text-right">Shows</th><th className="text-right">then</th>
                  <th className="text-right">Money</th><th className="text-right">then</th>
                </tr>
              </thead>
              <tbody>
                {[...race.weeks].reverse().map(w => (
                  <tr key={w.week} data-testid="ghost-week">
                    <td>{w.week}</td>
                    {MEASURES.map(m => (
                      <WeekCells key={m.key} you={m.show(w.you[m.key])} them={m.show(w.them[m.key])}
                        className={lead(w.you[m.key], w.them[m.key]).className} />
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </details>
        </>
      )}
    </section>
  );
}

function WeekCells({ you, them, className }: { you: string; them: string; className: string }) {
  return <><td className={`text-right ${className}`}>{you}</td><td className="text-right text-gray-500">{them}</td></>;
}
