import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type Contest, type ContestPage } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';

/** Win a contract: who's left, who's up for the vote, and your say in it. */
export default function ContestPanel({ worldId, federationId, dayKey }: {
  worldId: string; federationId?: string | null; dayKey?: string | null;
}) {
  const [page, setPage] = useState<ContestPage | null>(null);
  const [title, setTitle] = useState('Win a Contract');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getContests(worldId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.contests)) setPage(data); })
      .catch(() => { /* nothing to show */ });
    return () => controller.abort();
  }, [worldId, dayKey]);

  if (!page) return null;
  const mine = page.contests.find(c => c.federation_id === federationId);
  const canStart = !!federationId && mine?.status !== 'on' && (!mine || !dayKey || mine.again <= dayKey);
  if (page.contests.length === 0 && !canStart) return null;

  const act = async (fn: () => Promise<ContestPage>) => {
    setBusy(true);
    setError('');
    try {
      setPage(await fn());
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const nameOf = (c: Contest, id: string | null) => c.hopefuls.find(h => h.id === id)?.name ?? '';

  return (
    <section aria-labelledby="contests" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <h3 id="contests" className="font-medium text-white">Win a contract</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {page.contests.map(c => {
        const own = c.federation_id === federationId;
        return (
          <article key={c.federation_id} className="space-y-2 rounded bg-surface p-3">
            <p className="text-gray-200">{c.title} <span className="text-xs text-gray-400">{c.federation}{c.status === 'on' && `, week ${c.week}`}</span></p>
            {c.challenge && <p className="text-xs text-gray-400">This week: {c.challenge.name}. It tests {c.challenge.tests}.</p>}
            {c.status === 'over' && c.winner && <p className="text-amber-300">{nameOf(c, c.winner)} won it.</p>}
            {c.bottom.length === 2 && (
              <div className="space-y-1">
                <p className="text-xs text-gray-400">
                  {own ? (c.save ? `You're keeping ${nameOf(c, c.save)}.` : c.saved ? "You've used your one overrule." : 'The vote decides, unless you overrule it. You can do that once.')
                    : `Who should stay? The vote closes on ${c.closes}.`}
                </p>
                <div className="flex flex-wrap gap-2">
                  {c.bottom.map(id => (
                    <button key={id} type="button" className={button} disabled={busy || (own && c.saved) || c.your_vote === id}
                      onClick={() => void act(() => own ? api.overruleContest(c.federation_id, id) : api.voteInContest(worldId, c.federation_id, id))}>
                      Keep {nameOf(c, id)}{c.your_vote === id && ' (your vote)'}
                    </button>
                  ))}
                </div>
              </div>
            )}
            {c.status === 'on' && (
              <ul className="grid gap-x-4 gap-y-0.5 text-xs sm:grid-cols-2">
                {c.hopefuls.map(h => (
                  <li key={h.id} className={h.out ? 'text-gray-500' : 'text-gray-300'}>
                    <Link to={`/wrestlers/${h.id}`} className="hover:underline">{h.name}</Link>, {h.age}, {h.style}
                    {h.out ? `, out in week ${h.out}` : h.score != null && `, scored ${h.score}`}
                  </li>
                ))}
              </ul>
            )}
            {c.story.length > 0 && (
              <details className="text-xs text-gray-400">
                <summary className="cursor-pointer">The story so far</summary>
                <ul className="mt-1 space-y-0.5">{c.story.map((line, i) => <li key={i}>{line}</li>)}</ul>
              </details>
            )}
          </article>
        );
      })}
      {canStart && federationId && (
        <form className="flex flex-wrap items-center gap-2 text-xs text-gray-400"
          onSubmit={e => { e.preventDefault(); void act(() => api.startContest(federationId, title)); }}>
          <p className="w-full">{page.hopefuls} newcomers, one sent home a week, and the last one signs at ${page.salary} a week. It costs ${page.weekly_cost.toLocaleString()} a week.</p>
          <input value={title} maxLength={60} onChange={e => setTitle(e.target.value)} aria-label="Contest name"
            className="rounded border border-gray-700 bg-surface px-2 py-1 text-gray-200" />
          <button type="submit" className={button} disabled={busy}>Open the doors</button>
        </form>
      )}
    </section>
  );
}
