import { useEffect, useState } from 'react';
import { api, type Fantasy } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import WrestlerLink from './WrestlerLink';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const field = 'rounded border border-gray-700 bg-surface px-2 py-1 text-xs text-gray-200';

function Pick({ label, value, choices, taken, onChange }: {
  label: string; value: string; choices: Fantasy['choices']; taken: string[]; onChange: (id: string) => void;
}) {
  return (
    <select aria-label={label} value={value} onChange={e => onChange(e.target.value)} className={field}>
      <option value="">{label}</option>
      {choices.map(c => (
        <option key={c.id} value={c.id} disabled={c.id !== value && taken.includes(c.id)}>
          {c.name} ({c.promotion}), {c.price}{c.hurt ? ', hurt' : ''}
        </option>
      ))}
    </select>
  );
}

/** Draft five wrestlers for the year and see how they're doing against everyone else's. */
export default function FantasyPanel({ worldId, dayKey }: { worldId: string; dayKey?: string | null }) {
  const [view, setView] = useState<Fantasy | null>(null);
  const [five, setFive] = useState<string[]>([]);
  const [name, setName] = useState('');
  const [out, setOut] = useState('');
  const [into, setInto] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getFantasy(worldId, controller.signal)
      .then(data => {
        if (controller.signal.aborted || !Array.isArray(data?.board)) return;
        setView(data);
        setFive(f => (f.length ? f : Array(data.size).fill('')));
      })
      .catch(() => { /* the page is fine without it */ });
    return () => controller.abort();
  }, [worldId, dayKey]);

  if (!view) return null;
  const act = async (fn: () => Promise<Fantasy>) => {
    setBusy(true);
    setError('');
    try {
      setView(await fn());
      setOut('');
      setInto('');
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const spent = five.reduce((n, id) => n + (view.choices.find(c => c.id === id)?.price ?? 0), 0);
  const mine = view.board.find(r => r.you);
  const now = mine?.picks.filter(p => !p.left) ?? [];
  const s = view.scoring;

  return (
    <section aria-labelledby="fantasy" className="space-y-3 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h3 id="fantasy" className="font-medium text-white">Fantasy teams, {view.year}</h3>
      <p className="text-xs text-gray-400">
        A win is {s.win} points, any other match {s.appearance}, a match of four stars or more {s.classic} extra, and a new title {s.title}.
      </p>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {!view.drafted && view.can_pick && (
        <form className="space-y-2" onSubmit={e => { e.preventDefault(); void act(() => api.draftFantasy(worldId, five, name)); }}>
          <p className="text-xs">Draft {view.size} wrestlers. Together they can't be over {view.cap} popularity.</p>
          <div className="grid gap-2 sm:grid-cols-2">
            {five.map((id, i) => (
              <Pick key={i} label={`Pick ${i + 1}`} value={id} choices={view.choices} taken={five}
                onChange={v => setFive(five.map((x, n) => (n === i ? v : x)))} />
            ))}
            <input aria-label="Team name" placeholder="Team name" maxLength={40} value={name} onChange={e => setName(e.target.value)} className={field} />
          </div>
          <p className={`text-xs ${spent > view.cap ? 'text-red-300' : 'text-gray-400'}`}>{spent} of {view.cap} used</p>
          <button type="submit" className={button} disabled={busy || spent > view.cap || five.some(id => !id)}>Draft this team</button>
        </form>
      )}
      {!view.drafted && !view.can_pick && <p className="text-xs text-gray-400">The next draft opens on January 1.</p>}

      {view.board.length > 0 && (
        <ol className="space-y-2">
          {view.board.map((r, i) => (
            <li key={`${r.name}-${i}`} className={r.you ? 'text-amber-300' : ''}>
              <div className="flex justify-between gap-2"><span>{i + 1}. {r.name}{r.pundit && <span className="text-xs text-gray-400"> (pundit)</span>}</span><span>{r.points}</span></div>
              <p className="text-xs text-gray-400">
                {r.picks.map((p, n) => (
                  <span key={`${p.id}-${n}`}>{n > 0 && ', '}<WrestlerLink id={p.id} name={p.name} /> {p.points}{p.left && ' (left)'}</span>
                ))}
              </p>
            </li>
          ))}
        </ol>
      )}

      {view.drafted && view.can_pick && (
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Who leaves" value={out} onChange={e => setOut(e.target.value)} className={field}>
            <option value="">Swap one out</option>
            {now.map(p => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
          <Pick label="Who comes in" value={into} choices={view.choices} taken={now.map(p => p.id)} onChange={setInto} />
          <button type="button" className={button} disabled={busy || !out || !into} onClick={() => void act(() => api.swapFantasy(worldId, out, into))}>Swap</button>
        </div>
      )}
      {view.drafted && !view.can_pick && view.next_swap && <p className="text-xs text-gray-400">You can swap one again from {view.next_swap}.</p>}
      {view.champions.length > 0 && (
        <p className="text-xs text-gray-400">Past winners: {view.champions.map(c => `${c.name} (${c.year}, ${c.points})`).join(', ')}</p>
      )}
    </section>
  );
}
