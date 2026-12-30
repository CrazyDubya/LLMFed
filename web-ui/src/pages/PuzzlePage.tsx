import { useEffect, useState } from 'react';
import { Link } from 'react-router';
import { api, type Puzzle } from '../api/client';
import Face from '../components/Face';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-3 py-1 text-sm text-gray-200 hover:border-gray-500 disabled:opacity-40';
const SPOTS = ['Opener', 'Second', 'Third', 'Semi-main', 'Main event'];

/** One card a day, the same problem for everyone. */
export default function PuzzlePage() {
  useDocumentTitle('Booking Puzzle');
  const [game, setGame] = useState<Puzzle | null>(null);
  const [card, setCard] = useState<string[][]>(SPOTS.map(() => ['', '']));
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getPuzzle(controller.signal).then(data => { if (!controller.signal.aborted) setGame(data); })
      .catch(e => { if (!controller.signal.aborted) setError(getErrorMessage(e)); });
    return () => controller.abort();
  }, []);

  const used = card.flat();
  const put = (i: number, side: number, id: string) => setCard(card.map((m, n) => (n === i ? m.map((w, k) => (k === side ? id : w)) : m)));
  const names = Object.fromEntries((game?.roster ?? []).map(w => [w.id, w.name]));
  const line = (c: string[][]) => c.map(m => m.map(w => names[w] ?? w).join(' vs ')).join(', ');
  const play = async () => {
    setBusy(true);
    setError('');
    try {
      setGame(await api.playPuzzle(card));
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const best = game ? Math.max(0, ...game.goes.map(g => g.score)) : 0;
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`LLMFed booking puzzle ${game!.day}: ${best} of 1,000 in ${game!.goes.length} ${game!.goes.length === 1 ? 'go' : 'goes'}`);
      setNote('Copied. It gives nothing away about the card.');
    } catch {
      setNote("Your browser wouldn't copy it.");
    }
  };

  return (
    <PageShell mainClassName="mx-auto max-w-4xl space-y-5 px-4 py-6 text-sm text-gray-300 sm:px-6">
        <Link to="/setup" className="text-gray-400 hover:text-gray-200">Your worlds</Link>
        <h1 className="text-2xl font-bold text-amber-400">Booking puzzle of the day</h1>
        {error && <p role="alert" className="text-red-400">{error}</p>}
        {!game && !error && <p className="text-gray-400">Loading today's puzzle…</p>}
        {game && (
          <>
            <p className="text-gray-400">
              {game.day}. Everyone gets the same roster and the same problems. Book {game.matches} matches for the best show you can.
              {game.streak > 1 && ` You've played ${game.streak} days in a row.`}
            </p>
            <ul className="list-disc space-y-1 pl-5" aria-label="Tonight's problems">{game.rules.map(r => <li key={r}>{r}</li>)}</ul>

            <section aria-label="Roster" className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {game.roster.map(w => (
                <div key={w.id} className={`flex items-center gap-2 rounded border border-gray-800 p-2 ${used.includes(w.id) ? 'opacity-50' : ''}`}>
                  <Face who={{ ...w, height_cm: null, age: null }} size={44} />
                  <div>
                    <p className="text-white">{w.name}</p>
                    <p className="text-xs text-gray-400">
                      {w.alignment === 'heel' ? 'Bad' : 'Good'}, popularity {w.popularity}, best at {w.best}{w.condition < 100 ? `, condition ${w.condition}` : ''}
                    </p>
                  </div>
                </div>
              ))}
            </section>

            {game.left > 0 && (
              <form className="space-y-2" onSubmit={e => { e.preventDefault(); void play(); }}>
                {card.map((m, i) => (
                  <div key={SPOTS[i]} className="flex flex-wrap items-center gap-2">
                    <span className="w-24 text-gray-400">{SPOTS[i]}</span>
                    {m.map((id, side) => (
                      <select key={side} aria-label={`${SPOTS[i]}, ${side ? 'second' : 'first'} wrestler`} value={id} onChange={e => put(i, side, e.target.value)}
                        className="rounded border border-gray-700 bg-surface px-2 py-1 text-gray-200">
                        <option value="">Pick</option>
                        {game.roster.map(w => <option key={w.id} value={w.id} disabled={w.id !== id && used.includes(w.id)}>{w.name}</option>)}
                      </select>
                    ))}
                  </div>
                ))}
                <button type="submit" className={button} disabled={busy || used.some(w => !w)}>
                  Run the show ({game.left} {game.left === 1 ? 'go' : 'goes'} left)
                </button>
              </form>
            )}

            {game.goes.length > 0 && (
              <section aria-label="Your goes" className="space-y-2">
                <h2 className="heading-display font-semibold text-white">Your goes</h2>
                {game.goes.map((g, i) => (
                  <div key={i} className="rounded border border-gray-800 p-2">
                    <p><strong className="text-amber-300">{g.score}</strong>: matches {g.parts.matches}, crowd {g.parts.crowd}, story {g.parts.story}</p>
                    <p className="text-xs text-gray-400">{g.card.map((m, n) => `${m.map(w => names[w]).join(' vs ')} ${g.ratings[n].toFixed(1)}★`).join(', ')}</p>
                  </div>
                ))}
                <button type="button" className={button} onClick={() => void copy()}>Copy your score</button>
                {note && <p role="status" className="text-xs text-gray-400">{note}</p>}
              </section>
            )}
            {game.best_found && (
              <p className="text-xs text-gray-400">The best card we found scores {game.best_found.score}: {line(game.best_found.card)}. A new puzzle comes tomorrow.</p>
            )}
            {game.board.length > 0 && (
              <section aria-label="Today's scores">
                <h2 className="heading-display font-semibold text-white">Today, among people in your worlds</h2>
                <ol className="space-y-1">
                  {game.board.map((b, i) => (
                    <li key={i} className={`flex justify-between ${b.you ? 'text-amber-300' : ''}`}><span>{i + 1}. {b.name}</span><span>{b.score}</span></li>
                  ))}
                </ol>
              </section>
            )}
          </>
        )}
    </PageShell>
  );
}
