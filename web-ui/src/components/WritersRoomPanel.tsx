import { useEffect, useState } from 'react';
import { api, type WritersRoom } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-0.5 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';

/** Writers on the payroll and the feuds they're pitching this week. */
export default function WritersRoomPanel({ federationId, dayKey, onStarted }: { federationId: string; dayKey?: string | null; onStarted?: () => void }) {
  const [room, setRoom] = useState<WritersRoom | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getWriters(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && Array.isArray(data?.staff)) setRoom(data); })
      .catch(() => { /* the page is fine without it */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!room) return null;
  const act = async (fn: () => Promise<WritersRoom>, started = false) => {
    setBusy(true);
    setError('');
    try {
      setRoom(await fn());
      if (started) onStarted?.();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const stars = (n: number) => `skill ${n} of 5`;

  return (
    <section aria-labelledby="writers-room" className="space-y-3 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h3 id="writers-room" className="font-medium text-white">Writers' room</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {room.staff.length === 0 && <p className="text-xs text-gray-400">Hire up to {room.most} writers. Each pitches a feud every Monday.</p>}

      {room.pitches.map(p => (
        <div key={p.id} className="space-y-1 rounded border border-gray-800 p-2">
          <p className="text-white">{p.kind}: {p.title}</p>
          <ol className="list-decimal pl-5 text-xs text-gray-400">{p.beats.map(b => <li key={b}>{b}</li>)}</ol>
          <div className="flex items-center gap-2">
            <span className="text-xs text-gray-400">From {p.writer}</span>
            <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.answerWriterPitch(federationId, p.id, true), true)}>Start this feud</button>
            <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.answerWriterPitch(federationId, p.id, false))}>Bin it</button>
          </div>
        </div>
      ))}

      {room.staff.length > 0 && (
        <ul className="space-y-2">
          {room.staff.map(w => (
            <li key={w.id} className="flex flex-wrap items-center gap-2">
              <span className="min-w-48 flex-1">{w.name}, {w.spirits}
                <span className="block text-xs text-gray-400">{w.taste}. {stars(w.skill)}, ${w.wage} a week.{w.tired && ` ${w.straight} weeks without a break.`}</span>
              </span>
              <button type="button" className={button} disabled={busy} aria-pressed={w.resting}
                onClick={() => void act(() => api.restWriter(federationId, w.id, !w.resting))}>{w.resting ? 'Off next week' : 'Give a week off'}</button>
              <button type="button" className={button} disabled={busy} aria-label={`Let ${w.name} go`}
                onClick={() => void act(() => api.letWriterGo(federationId, w.id))}>Let go</button>
            </li>
          ))}
        </ul>
      )}

      {room.staff.length < room.most && room.looking.length > 0 && (
        <details>
          <summary className="cursor-pointer text-xs text-gray-400">Who's looking for work ({room.looking.length})</summary>
          <ul className="mt-2 space-y-2">
            {room.looking.map(w => (
              <li key={w.id} className="flex flex-wrap items-center gap-2">
                <span className="min-w-48 flex-1">{w.name}<span className="block text-xs text-gray-400">{w.taste}. {stars(w.skill)}</span></span>
                <button type="button" className={button} disabled={busy} aria-label={`Hire ${w.name}`}
                  onClick={() => void act(() => api.hireWriter(federationId, w.id))}>Hire for ${w.wage} a week</button>
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
