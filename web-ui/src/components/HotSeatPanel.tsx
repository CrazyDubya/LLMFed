import { useState } from 'react';
import { api, ApiError } from '../api/client';
import { useAuth } from '../context/AuthContext';
import { getErrorMessage } from '../utils/errors';
import { MOST_SEATS, readHotSeat, takeSeat } from '../utils/hotSeat';

const field = 'mt-1 block w-full rounded border border-gray-700 bg-surface px-2 py-1 text-gray-200';

/** Let somebody else play their own promotion on this device, taking turns. */
export default function HotSeatPanel({ worldId, onSeated = () => window.location.assign('/play') }: { worldId: string; onSeated?: () => void }) {
  const { user } = useAuth();
  const [name, setName] = useState('');
  const [password, setPassword] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const seats = readHotSeat()?.seats ?? [];
  if (!user) return null;

  const seat = async () => {
    setBusy(true);
    setError('');
    try {
      const them = await api.login({ username: name.trim(), password });
      if (them.user.id === user.id) throw new Error("That's you. Whoever you share with needs their own account.");
      const player = await api.getMyPlayer(worldId, them.access_token).catch((e: unknown) => {
        if (e instanceof ApiError && e.status !== 404 && e.status !== 403) throw e;
        throw new Error('They have to join this world first, with an invite from its host.');
      });
      takeSeat({ id: user.id, name: user.display_name || user.username }, worldId,
        { id: them.user.id, name: them.user.display_name || them.user.username, token: them.access_token, refreshToken: them.refresh_token, player });
      onSeated();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setPassword('');
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="hot-seat" className="space-y-2 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h3 id="hot-seat" className="font-medium text-white">Hot seat</h3>
      <p className="text-xs text-gray-400">
        {seats.length > 1 ? `Sharing this device: ${seats.map(s => s.name).join(', ')}.` : 'Share this device with another player in this world. You take turns, and a cover hides your plans when you pass it over.'}
        {' '}Everyone stays signed in here until you stop sharing, so only do this with people you trust.
      </p>
      {seats.length < MOST_SEATS && (
        <form className="flex flex-wrap items-end gap-2" onSubmit={e => { e.preventDefault(); void seat(); }}>
          <label className="text-xs text-gray-400">Their username
            <input className={field} value={name} onChange={e => setName(e.target.value)} autoComplete="off" />
          </label>
          <label className="text-xs text-gray-400">Their password
            <input className={field} type="password" value={password} onChange={e => setPassword(e.target.value)} autoComplete="off" />
          </label>
          <button type="submit" disabled={busy || !name.trim() || !password}
            className="rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40">Give them a seat</button>
        </form>
      )}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
