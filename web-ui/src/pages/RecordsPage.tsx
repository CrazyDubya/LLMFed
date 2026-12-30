import { Link, useSearchParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';
import MyStarsPanel from '../components/MyStarsPanel';
import WrestlerLink from '../components/WrestlerLink';
import { getErrorMessage } from '../utils/errors';
import { backTarget } from '../utils/backTarget';
import { useGame } from '../context/GameContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';

/** The world's record book: longest reigns, best-rated matches, longest win streaks and most wins. */
export default function RecordsPage() {
  useDocumentTitle("Record Book");
  const [searchParams] = useSearchParams();
  const { worldId: gameWorldId, playerType } = useGame();
  const queryWorldId = searchParams.get('world') || null;
  const worldId = queryWorldId || gameWorldId;
  const back = backTarget(playerType, queryWorldId);
  const { data: book, error, isLoading } = useQuery({
    queryKey: ['record-book', worldId],
    queryFn: ({ signal }) => api.getRecordBook(worldId!, signal),
    enabled: !!worldId,
  });

  if (!worldId) return <PageShell mainClassName="p-6 text-gray-400">Pick a world first.</PageShell>;
  if (isLoading) return <PageShell mainClassName="p-6 text-gray-400">Loading the record book…</PageShell>;
  if (error || !book) {
    return (
      <PageShell mainClassName="p-6">
        <p role="alert" className="text-red-400 text-sm">{error ? getErrorMessage(error) : 'No record book yet.'}</p>
      </PageShell>
    );
  }

  const empty = !book.longest_reigns.length && !book.best_matches.length && !book.win_streaks.length;
  return (
    <PageShell>
      <div className="max-w-3xl mx-auto px-4 py-6 sm:px-6 space-y-5">
        <Link to={back.to} className="text-sm text-gray-400 hover:text-gray-200">{back.label}</Link>
        <h1 className="text-2xl font-bold text-amber-400">Record book</h1>
        {empty && <p className="text-sm text-gray-500">No records yet. Run a few shows.</p>}

        <MyStarsPanel worldId={worldId} />

        {book.longest_reigns.length > 0 && (
          <section aria-label="Longest reigns">
            <h2 className="heading-display text-sm font-semibold text-gray-300 mb-1">Longest reigns</h2>
            <ol className="space-y-1 text-sm">
              {book.longest_reigns.map((r, i) => (
                <li key={`${r.championship_id}-${r.wrestler_id}-${i}`} className="flex justify-between gap-2">
                  <span>
                    <WrestlerLink id={r.wrestler_id} name={r.wrestler} className="text-gray-200" />
                    <span className="text-gray-400">, </span>
                    <Link to={`/titles/${r.championship_id}`} className="text-gray-400 hover:underline">{r.title}</Link>
                  </span>
                  <span className="text-xs text-gray-400">{r.days} days{r.current ? ' and counting' : ''}</span>
                </li>
              ))}
            </ol>
          </section>
        )}

        {book.best_matches.length > 0 && (
          <section aria-label="Best-rated matches">
            <h2 className="heading-display text-sm font-semibold text-gray-300 mb-1">Best-rated matches</h2>
            <ol className="space-y-1 text-sm">
              {book.best_matches.map(m => (
                <li key={m.match_id} className="flex justify-between gap-2">
                  <span className="text-gray-200">
                    {m.wrestlers.map((w, i) => (
                      <span key={w.id}>
                        {i > 0 && ' vs '}
                        <WrestlerLink id={w.id} name={w.name} />
                      </span>
                    ))}
                  </span>
                  <span className="text-xs text-gray-400">
                    {m.rating.toFixed(2)} stars{m.show ? ` · ${m.show}` : ''}{m.date ? ` · ${m.date}` : ''}
                  </span>
                </li>
              ))}
            </ol>
          </section>
        )}

        {book.win_streaks.length > 0 && (
          <section aria-label="Longest win streaks">
            <h2 className="heading-display text-sm font-semibold text-gray-300 mb-1">Longest win streaks</h2>
            <ol className="space-y-1 text-sm">
              {book.win_streaks.map(s => (
                <li key={s.wrestler_id} className="flex justify-between gap-2">
                  <WrestlerLink id={s.wrestler_id} name={s.wrestler} className="text-gray-200" />
                  <span className="text-xs text-gray-400">{s.streak} wins{s.active ? ', still going' : ''}</span>
                </li>
              ))}
            </ol>
          </section>
        )}

        {book.most_wins.length > 0 && (
          <section aria-label="Most wins">
            <h2 className="heading-display text-sm font-semibold text-gray-300 mb-1">Most wins</h2>
            <ol className="space-y-1 text-sm">
              {book.most_wins.map(w => (
                <li key={w.wrestler_id} className="flex justify-between gap-2">
                  <WrestlerLink id={w.wrestler_id} name={w.wrestler} className="text-gray-200" />
                  <span className="text-xs text-gray-400">{w.wins} of {w.matches}</span>
                </li>
              ))}
            </ol>
          </section>
        )}
      </div>
    </PageShell>
  );
}
