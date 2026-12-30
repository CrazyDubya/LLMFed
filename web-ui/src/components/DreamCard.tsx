import { useState } from 'react';
import { api, type DreamPick, type Supercard } from '../api/client';
import { matchupLine, stars } from '../utils/dreamMatch';
import { getErrorMessage } from '../utils/errors';

type Entry = { line: string; pick: DreamPick };
const small = 'rounded border border-gray-700 px-1.5 text-gray-300 hover:border-gray-500 disabled:opacity-40';

/** A supercard in the making: order the matches, run the lot, see the rating and the house. */
export default function DreamCard({ worldId, card, onChange, onOpen }: {
  worldId: string; card: Entry[]; onChange: (card: Entry[]) => void; onOpen: (dreamId: string) => void;
}) {
  const [result, setResult] = useState<Supercard | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const move = (i: number, by: number) => {
    const next = [...card];
    [next[i], next[i + by]] = [next[i + by], next[i]];
    onChange(next);
  };
  const run = async () => {
    setBusy(true);
    setError('');
    try {
      setResult(await api.runSupercard(worldId, card.map(c => c.pick)));
      onChange([]);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  if (card.length === 0 && !result) return null;
  return (
    <section aria-label="Supercard" className="rounded border border-gray-800 p-3 space-y-2 text-xs text-gray-300">
      {card.length > 0 && (
        <>
          <h4 className="font-semibold text-gray-200">Your supercard</h4>
          <ol className="space-y-1">
            {card.map((c, i) => (
              <li key={`${i}-${c.line}`} className="flex items-center gap-1">
                <span className="flex-1">{i === card.length - 1 ? 'Main event: ' : `${i + 1}. `}{c.line}</span>
                <button type="button" className={small} disabled={i === 0} aria-label={`Move ${c.line} earlier`} onClick={() => move(i, -1)}>↑</button>
                <button type="button" className={small} disabled={i === card.length - 1} aria-label={`Move ${c.line} later`} onClick={() => move(i, 1)}>↓</button>
                <button type="button" className={small} aria-label={`Drop ${c.line}`} onClick={() => onChange(card.filter((_, j) => j !== i))}>×</button>
              </li>
            ))}
          </ol>
          <button type="button" disabled={busy || card.length < 3} onClick={() => void run()}
            className="w-full rounded bg-amber-700 px-3 py-2 text-sm text-white hover:bg-amber-600 disabled:opacity-50">
            {busy ? 'Running the show...' : card.length < 3 ? `Add ${3 - card.length} more to run it` : 'Run the supercard'}
          </button>
        </>
      )}
      {error && <p role="alert" className="text-red-400">{error}</p>}
      {result && (
        <div className="space-y-1">
          <p className="text-sm font-semibold text-amber-300">
            {result.rating.toFixed(1)} stars in front of {result.crowd.toLocaleString()}{result.crowd >= result.stadium ? ', a sellout' : ''}
          </p>
          <p className="text-gray-500">
            {result.flow > 0 ? `The way the card built was worth ${result.flow.toFixed(1)}.` : result.flow < 0 ? 'Every match felt the same, and it cost you.' : 'The card neither built nor sagged.'}
          </p>
          <ul className="space-y-1">
            {result.matches.map(m => (
              <li key={m.id}>
                <button type="button" onClick={() => onOpen(m.id)} className="text-left hover:text-white">
                  {matchupLine(m)}: {m.result} {stars(m.match_rating)}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
