import { useEffect, useState } from 'react';
import { api, type TagRankings } from '../api/client';

interface TagRankingsPanelProps {
  federationId: string;
  dayKey?: string | null;
}

/** Tag teams ranked by their last 90 days together, and a contending team for each tag title. */
export default function TagRankingsPanel({ federationId, dayKey }: TagRankingsPanelProps) {
  const [view, setView] = useState<TagRankings | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getTagRankings(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.ranked)) setView(data); })
      .catch(() => { /* the singles rankings still show without this */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view || (view.ranked.length === 0 && view.titles.length === 0)) return null;
  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="tag-rankings-heading">
      <h3 id="tag-rankings-heading" className="text-sm font-semibold text-amber-300">Tag team rankings</h3>
      {view.titles.map(t => (
        <p key={t.championship_id} className="text-xs text-gray-400" data-testid="tag-title-line">
          {t.title}: {t.champion_team ? `${t.champion_team} hold it` : 'vacant'}
          {t.contender_team ? `, ${t.contender_team} are next in line` : ''}
        </p>
      ))}
      {view.ranked.length === 0 ? <p className="text-xs text-gray-500">No team has worked together in the last {view.window_days} days.</p> : (
        <ol className="text-sm space-y-1">
          {view.ranked.map(r => (
            <li key={r.team_id} className="flex justify-between gap-2" data-testid="ranked-team">
              <span className="text-gray-100">{r.rank}. {r.name}</span>
              <span className="text-xs text-gray-500">{r.wins}-{r.losses}{r.draws ? `-${r.draws}` : ''} · {r.score}</span>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
