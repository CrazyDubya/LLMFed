import { useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type BookerCareer } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import BookerPanel from './BookerPanel';

const day = 'rounded bg-amber-700 px-4 py-2 text-sm text-white hover:bg-amber-600 disabled:bg-gray-700';

/** The promoter page for a booker with no promotion: find work, and let the days pass. */
export default function BetweenJobs({ worldId, onExit }: { worldId: string; onExit: () => void }) {
  const [career, setCareer] = useState<BookerCareer | null | undefined>(undefined);
  const [today, setToday] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function advance(days: number) {
    setBusy(true);
    setError('');
    try {
      const result = await api.advanceWorld(worldId, days);
      setToday(String(result?.game_date ?? `${today}+${days}`));
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto max-w-3xl p-6">
      {career ? (
        <div className="mb-4 flex flex-wrap items-center gap-2">
          <button type="button" className={day} disabled={busy} onClick={() => void advance(1)}>Next Day</button>
          <button type="button" className={day} disabled={busy} onClick={() => void advance(7)}>Next Week</button>
          <Link to={`/watch/${worldId}`} className="text-sm text-amber-300 hover:underline">Watch the shows</Link>
          <button type="button" className="ml-auto text-sm text-gray-400 hover:text-gray-200" onClick={onExit}>Exit</button>
        </div>
      ) : (
        <div className="p-8 text-center text-gray-400">No active game. <button type="button" onClick={onExit} className="text-amber-400">Start a new game</button></div>
      )}
      {error && <p role="alert" className="mb-2 text-sm text-red-400">{error}</p>}
      <BookerPanel worldId={worldId} dayKey={today} onCareer={setCareer} />
    </main>
  );
}
