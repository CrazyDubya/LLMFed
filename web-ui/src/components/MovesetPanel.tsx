import { useEffect, useState } from 'react';
import { api, type Moveset } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const field = 'rounded border border-gray-700 bg-surface px-2 py-1 text-xs text-gray-200';

/** A wrestler's eight moves. Whoever is in charge of them can swap and name each one. */
export default function MovesetPanel({ wrestlerId }: { wrestlerId: string }) {
  const [set, setSet] = useState<Moveset | null>(null);
  const [draft, setDraft] = useState<{ move: string; name: string }[] | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    setSet(null);
    setDraft(null);
    api.getMoveset(wrestlerId, controller.signal).then(setSet).catch(() => { /* the page is fine without it */ });
    return () => controller.abort();
  }, [wrestlerId]);

  if (!set) return null;

  const save = async (moves: { move: string; name: string }[] | null) => {
    setBusy(true);
    setError('');
    try {
      setSet(await api.setMoveset(wrestlerId, moves));
      setDraft(null);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const put = (i: number, change: Partial<{ move: string; name: string }>) =>
    setDraft(d => d && d.map((m, n) => (n === i ? { ...m, ...change } : m)));

  return (
    <section aria-label="Moves">
      <div className="mb-1 flex flex-wrap items-center justify-between gap-2">
        <h2 className="heading-display text-sm font-semibold text-gray-300">Moves</h2>
        {set.can_change && !draft && (
          <button type="button" className={button} onClick={() => setDraft(set.moves.map(({ move, name }) => ({ move, name })))}>Change moves</button>
        )}
      </div>
      {!draft ? (
        <ul className="grid gap-x-4 text-sm sm:grid-cols-2">
          {set.moves.map(m => (
            <li key={m.move} className="flex justify-between gap-2">
              <span className="text-gray-200">{m.name}</span>
              <span className="text-xs text-gray-400">{m.name === m.move ? '' : `${m.move}, `}{m.kind}</span>
            </li>
          ))}
        </ul>
      ) : (
        <form className="space-y-2" onSubmit={e => { e.preventDefault(); void save(draft); }}>
          {draft.map((m, i) => (
            <div key={i} className="flex flex-wrap gap-2">
              <select aria-label={`Move ${i + 1}`} className={field} value={m.move}
                onChange={e => put(i, { move: e.target.value, name: m.name === m.move ? e.target.value : m.name })}>
                {Object.entries(set.choices).map(([kind, names]) => (
                  <optgroup key={kind} label={kind}>
                    {names.map(n => <option key={n} value={n} disabled={n !== m.move && draft.some(d => d.move === n)}>{n}</option>)}
                  </optgroup>
                ))}
              </select>
              <input aria-label={`Name for move ${i + 1}`} className={`${field} flex-1`} maxLength={40} value={m.name}
                onChange={e => put(i, { name: e.target.value })} />
            </div>
          ))}
          <p className="text-xs text-gray-500">The kind of move decides which skill it uses. A name is only a name.</p>
          <div className="flex flex-wrap gap-2">
            <button type="submit" className={button} disabled={busy}>Save the set</button>
            <button type="button" className={button} disabled={busy} onClick={() => { setDraft(null); setError(''); }}>Never mind</button>
            {set.own && <button type="button" className={button} disabled={busy} onClick={() => void save(null)}>Back to their usual moves</button>}
          </div>
        </form>
      )}
      {error && <p role="alert" className="mt-1 text-xs text-red-300">{error}</p>}
    </section>
  );
}
