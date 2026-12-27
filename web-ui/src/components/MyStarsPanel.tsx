import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type MyStarList } from '../api/client';

function Rows({ title, rows }: { title: string; rows: MyStarList['favorites'] }) {
  if (rows.length === 0) return null;
  return (
    <div>
      <h4 className="mb-1 text-xs uppercase tracking-wide text-gray-400">{title}</h4>
      <ul className="space-y-1">
        {rows.map(r => (
          <li key={r.match_id} className="flex justify-between gap-3">
            <Link to={`/show/${r.show_id}`} className="hover:underline">{r.names.join(' vs ')}
              <span className="block text-xs text-gray-500">{r.show}, {r.date}</span></Link>
            <span className="shrink-0 text-xs text-gray-400">you {r.yours}{r.game !== null && `, game ${r.game.toFixed(2)}`}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Every match you rated yourself, and where you and the game part ways. */
export default function MyStarsPanel({ worldId }: { worldId: string }) {
  const [list, setList] = useState<MyStarList | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    api.getMyStarList(worldId, controller.signal)
      .then(data => { if (!controller.signal.aborted && Array.isArray(data?.favorites)) setList(data); })
      .catch(() => { /* nothing rated */ });
    return () => controller.abort();
  }, [worldId]);

  if (!list || list.count === 0) return null;
  return (
    <section aria-labelledby="my-stars" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <h3 id="my-stars" className="font-medium text-white">Your star ratings</h3>
      <p className="text-xs text-gray-400">
        {list.count} {list.count === 1 ? 'match' : 'matches'} rated.
        {list.lean !== null && (Math.abs(list.lean) < 0.1 ? ' You and the game see it the same way.'
          : ` You give ${Math.abs(list.lean)} ${list.lean > 0 ? 'more' : 'fewer'} stars than the game on average.`)}
      </p>
      <Rows title="Your favorites" rows={list.favorites} />
      <Rows title="Where you and the game disagree" rows={list.arguments} />
    </section>
  );
}
