import { useEffect, useState } from 'react';
import { api, type PromotionWar } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { SectionHeading } from './ui';

interface PromotionWarPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the standings are read again. */
  dayKey?: string | null;
}

function formatRating(value: number | null | undefined): string {
  return value == null ? '-' : value.toFixed(1);
}

/** Market share, show ratings and weeks won for every promotion in the world. */
export default function PromotionWarPanel({ worldId, dayKey }: PromotionWarPanelProps) {
  const [war, setWar] = useState<PromotionWar | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getPromotionWar(worldId, controller.signal)
      .then(next => {
        if (controller.signal.aborted) return;
        setWar(next);
        setError(null);
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(`Could not load the promotion war: ${getErrorMessage(err)}`);
      });
    return () => controller.abort();
  }, [worldId, dayKey]);

  const promotions = Array.isArray(war?.promotions) ? war.promotions : [];
  const headToHead = Array.isArray(war?.head_to_head) ? war.head_to_head : [];

  return (
    <div className="bg-inset border border-gray-800 rounded-lg p-4" data-testid="promotion-war-panel">
      <div className="flex items-center justify-between mb-3">
        <SectionHeading as="h2" variant="panel" className="text-sm font-semibold text-gray-300">Promotion War</SectionHeading>
        {war?.weeks != null && <span className="text-xs text-gray-500">Last {war.weeks} weeks</span>}
      </div>

      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {!error && !war && <p className="text-xs text-gray-500">Loading standings...</p>}
      {war && promotions.length === 0 && <p className="text-xs text-gray-500">No promotions yet.</p>}

      {promotions.length > 0 && (
        <table className="w-full text-xs">
          <thead>
            <tr className="text-gray-500 text-left">
              <th className="font-normal pb-1">Promotion</th>
              <th className="font-normal pb-1 text-right">Share</th>
              <th className="font-normal pb-1 text-right">Rating</th>
              <th className="font-normal pb-1 text-right">Weeks won</th>
            </tr>
          </thead>
          <tbody>
            {promotions.map(p => (
              <tr key={p.federation_id} className={p.is_yours ? 'text-amber-400' : 'text-gray-300'}>
                <td className="py-0.5 truncate max-w-[9rem]" title={p.name}>
                  {p.short_name || p.name}
                  {p.is_yours && <span className="text-gray-500"> (you)</span>}
                  {!p.is_yours && p.player_run && <span className="text-gray-500"> (player)</span>}
                </td>
                <td className="py-0.5 text-right">{p.market_share.toFixed(1)}%</td>
                <td className="py-0.5 text-right">{formatRating(p.average_rating)}</td>
                <td className="py-0.5 text-right">{p.weeks_won}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}

      {headToHead.length > 0 && (
        <ul className="mt-3 border-t border-gray-800 pt-2 space-y-1" aria-label="Head to head">
          {headToHead.map(h => (
            <li key={`${h.federation_id}-${h.opponent_id}`} className="text-xs text-gray-400">
              {h.name} vs {h.opponent_name}: {h.wins}-{h.losses}
              {h.ties > 0 && `-${h.ties}`}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
