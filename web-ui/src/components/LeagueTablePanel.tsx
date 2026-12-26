import { useEffect, useState } from 'react';
import { api, type LeagueStandings } from '../api/client';

interface LeagueTablePanelProps {
  worldId: string;
  dayKey?: string | null;
}

/** The season's league table for the player-run promotions in a shared world. */
export default function LeagueTablePanel({ worldId, dayKey }: LeagueTablePanelProps) {
  const [view, setView] = useState<LeagueStandings | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getLeagueStandings(worldId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.table)) setView(data); })
      .catch(() => { /* the dashboard works without this */ });
    return () => controller.abort();
  }, [worldId, dayKey]);

  if (!view || !view.league || view.table.length === 0) return null;
  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="league-table-heading">
      <h3 id="league-table-heading" className="text-sm font-semibold text-amber-300">{view.year} league table</h3>
      <table className="w-full text-sm">
        <thead>
          <tr className="text-xs text-gray-400">
            <th className="text-left">Promotion</th>
            <th className="text-right">Points</th>
            <th className="text-right">Revenue</th>
            <th className="text-right">Rating</th>
            <th className="text-right">Trophies</th>
          </tr>
        </thead>
        <tbody>
          {view.table.map(row => (
            <tr key={row.federation_id} data-testid="league-row" className="border-t border-gray-800">
              <td className="py-1 text-gray-100">{row.position}. {row.name}</td>
              <td className="text-right text-gray-100">{row.points}</td>
              <td className="text-right text-gray-400">#{row.revenue_rank}</td>
              <td className="text-right text-gray-400">{row.average_rating == null ? '-' : row.average_rating.toFixed(2)}</td>
              <td className="text-right text-gray-400">{row.trophies}</td>
            </tr>
          ))}
        </tbody>
      </table>
      <p className="text-xs text-gray-500">
        Each column ranks the promotions; first place scores a point for every rival it beats. Revenue shows only the rank.
      </p>
      {view.past_champions && view.past_champions.length > 0 && (
        <p className="text-xs text-gray-400" data-testid="league-champions">
          Champions: {view.past_champions.map(c => `${c.year} ${c.name}`).join(', ')}
        </p>
      )}
    </section>
  );
}
