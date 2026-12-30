import { useEffect, useState } from 'react';
import { api, type RankedWrestler, type Rankings } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import WrestlerLink from './WrestlerLink';
import { SectionHeading } from './ui';

interface RankingsPanelProps {
  federationId: string;
  /** Changes when the day moves on, so the rankings are read again. */
  dayKey?: string | null;
}

function isRankings(data: unknown): data is Rankings {
  return !!data && typeof data === 'object' && Array.isArray((data as Rankings).divisions)
    && Array.isArray((data as Rankings).contenders);
}

/** How far a wrestler moved since a week ago, in words a screen reader can say. */
export function movementLabel(r: RankedWrestler): string {
  if (r.new) return 'new';
  if (!r.movement) return 'no change';
  return r.movement > 0 ? `up ${r.movement}` : `down ${-r.movement}`;
}

function movementSymbol(r: RankedWrestler): string {
  if (r.new) return 'NEW';
  if (!r.movement) return '–';
  return r.movement > 0 ? `▲${r.movement}` : `▼${-r.movement}`;
}

/** The promotion's division rankings and each singles title's number-one contender. */
export default function RankingsPanel({ federationId, dayKey }: RankingsPanelProps) {
  const [view, setView] = useState<Rankings | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getRankings(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && isRankings(data)) setView(data); })
      .catch(e => { if (!controller.signal.aborted) setError(getErrorMessage(e)); });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (error) return <p className="text-sm text-red-400" role="alert">{error}</p>;
  if (!view) return null;
  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="rankings-heading">
      <div>
        <SectionHeading id="rankings-heading" className="text-sm font-semibold text-amber-300">Rankings</SectionHeading>
        <p className="text-xs text-gray-500">From the last {view.window_days} days of matches, as of {view.as_of}.</p>
      </div>
      {view.contenders.length > 0 && (
        <ul className="space-y-1 text-sm" aria-label="Number-one contenders">
          {view.contenders.map(c => (
            <li key={c.championship_id} data-testid="contender">
              <span className="text-gray-400">{c.title}: </span>
              {c.contender_id && c.contender ? (
                <>number-one contender <WrestlerLink id={c.contender_id} name={c.contender} className="text-gray-100" /></>
              ) : <span className="text-gray-500">no contender yet</span>}
            </li>
          ))}
        </ul>
      )}
      <div className="grid gap-3 md:grid-cols-2">
        {view.divisions.map(d => (
          <div key={d.division}>
            <SectionHeading as="h3" className="text-xs uppercase tracking-wide text-gray-400">{d.label}</SectionHeading>
            {d.champions.map(ch => (
              <p key={ch.championship_id} className="text-xs text-amber-400">
                {ch.title} champion: <WrestlerLink id={ch.wrestler_id} name={ch.name} />
              </p>
            ))}
            {d.ranked.length === 0 ? (
              <p className="text-xs text-gray-500">Nobody has wrestled in this division lately.</p>
            ) : (
              <ol className="mt-1 space-y-0.5 text-sm">
                {d.ranked.map(r => (
                  <li key={r.wrestler_id} className="flex items-baseline gap-2" data-testid={`ranked-${d.division}`}>
                    <span className="w-5 text-right text-gray-500">{r.rank}</span>
                    <WrestlerLink id={r.wrestler_id} name={r.name} className="text-gray-100" />
                    {r.injured && <span className="text-xs text-red-400">injured</span>}
                    <span className="ml-auto text-xs text-gray-500">{r.wins}-{r.losses}{r.draws ? `-${r.draws}` : ''}</span>
                    <span className="w-10 text-right text-xs text-gray-400" aria-label={movementLabel(r)}>{movementSymbol(r)}</span>
                  </li>
                ))}
              </ol>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
