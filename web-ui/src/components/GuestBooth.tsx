import { useState } from 'react';
import { api, type BoothMoment, type GuestCall } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-3 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-50';

/** Players' own calls of a match, and the headset for anyone who wants a go. */
export default function GuestBooth({ matchId, guests, canCall }: { matchId: string; guests: GuestCall[]; canCall: boolean }) {
  const [moments, setMoments] = useState<BoothMoment[] | null>(null);
  const [lines, setLines] = useState<Record<number, string>>({});
  const [mine, setMine] = useState<GuestCall | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const act = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError('');
    try {
      await fn();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };
  const open = () => act(async () => setMoments((await api.getBoothMoments(matchId)).moments));
  const send = () => act(async () => {
    const call = await api.takeTheBooth(matchId, (moments ?? []).map(m => ({ spot_index: m.spot_index, line: lines[m.spot_index] ?? '' })));
    setMine(call);
    setMoments(null);
  });

  const shown = mine ? [mine, ...guests.filter(g => g.name !== mine.name)] : guests;
  if (!canCall && shown.length === 0) return null;
  return (
    <section aria-label="Guest booth" className="mt-3 space-y-2 border-t border-gray-800 pt-3 text-sm">
      {shown.map(g => (
        <details key={g.name} open={g === mine}>
          <summary className="cursor-pointer text-gray-300">
            {g.name} on the call: <span className="text-amber-300">{g.score.toFixed(1)} of 5</span>. {g.verdict}
          </summary>
          <ul className="mt-1 space-y-1 text-xs text-gray-400">
            {g.lines.filter(l => l.line).map(l => (
              <li key={l.spot_index}>“{l.line}” <span className="text-gray-500">{l.score.toFixed(1)}, {l.note}</span></li>
            ))}
          </ul>
        </details>
      ))}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {canCall && !moments && (
        <button type="button" className={button} disabled={busy} onClick={() => void open()}>
          {mine ? 'Call it again' : 'Take the booth'}
        </button>
      )}
      {moments && (
        <form className="space-y-2" onSubmit={e => { e.preventDefault(); void send(); }}>
          <p className="text-xs text-gray-400">Call the big moments in your own words. The finish counts double.</p>
          {moments.map(m => (
            <label key={m.spot_index} className="block text-xs text-gray-400">
              {m.what}{m.is_finish && ' (the finish)'}
              <input type="text" value={lines[m.spot_index] ?? ''} maxLength={200}
                onChange={e => setLines(prev => ({ ...prev, [m.spot_index]: e.target.value }))}
                className="mt-1 block w-full rounded border border-gray-700 bg-surface px-2 py-1.5 text-sm text-gray-200" />
            </label>
          ))}
          <div className="flex gap-2">
            <button type="submit" className={button} disabled={busy}>{busy ? 'Listening back...' : 'Hear the verdict'}</button>
            <button type="button" className={button} onClick={() => setMoments(null)}>Hand the headset back</button>
          </div>
        </form>
      )}
    </section>
  );
}
