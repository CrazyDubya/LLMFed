import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type Follows } from '../api/client';
import { SectionHeading } from './ui';

interface FollowingPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the list refreshes. */
  dayKey?: string | null;
}

/** The wrestlers you follow in this world: where each one works, what they hold and how they last did. */
export default function FollowingPanel({ worldId, dayKey }: FollowingPanelProps) {
  const [view, setView] = useState<Follows | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getFollows(worldId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.following)) setView(data); })
      .catch(() => { /* the list is a nicety; a failed read shows nothing */ });
    return () => controller.abort();
  }, [worldId, dayKey]);

  if (!view) return null;
  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="following-heading">
      <SectionHeading id="following-heading" className="text-sm font-semibold text-amber-300">
        Following <span className="text-gray-400 font-normal">({view.following.length} of {view.limit})</span>
      </SectionHeading>
      {view.following.length === 0 ? (
        <p className="text-xs text-gray-500">Follow anyone from their wrestler page to hear when they move, win or lose a title, get hurt or retire.</p>
      ) : (
        <ul className="divide-y divide-gray-800 text-sm">
          {view.following.map(f => {
            const status = [
              f.active ? (f.promotion ?? 'free agent') : 'retired',
              ...f.titles,
              f.injured ? 'injured' : null,
              f.contract_ends ? `contract to ${f.contract_ends}` : null,
            ].filter(Boolean).join(' · ');
            const last = f.last_match;
            return (
              <li key={f.wrestler_id} className="py-2" data-testid="followed-wrestler">
                <Link to={`/wrestlers/${f.wrestler_id}`} className="text-gray-100 hover:text-amber-300">{f.name}</Link>
                <span className="ml-2 text-xs text-gray-500">{status}</span>
                {last && (
                  <p className="text-xs text-gray-400">
                    Last: {last.result} at <Link to={`/show/${last.show_id}/page`} className="underline">{last.show}</Link>, {last.date}
                    {last.rating != null && ` (${last.rating.toFixed(2)}★)`}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
