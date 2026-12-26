import { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { api, type Crown, type Crowns } from '../api/client';
import { getErrorMessage } from '../utils/errors';

/** King and Queen of the Ring: start this year's brackets, or open the ones under way. Shown in June and July. */
export default function CrownPanel({ worldId, federationId }: { worldId: string; federationId: string }) {
  const navigate = useNavigate();
  const [data, setData] = useState<Crowns | null>(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    api.getCrowns(worldId, federationId, controller.signal).then(setData).catch(() => undefined);
    return () => controller.abort();
  }, [worldId, federationId]);

  if (!data?.open || !data.crowns?.length) return null;

  async function start(crown: Crown) {
    setBusy(true);
    try {
      const bracket = await api.startCrown(worldId, federationId, crown.gender);
      navigate(`/tournaments/${bracket.tournament_id}`);
    } catch (err) {
      setError(getErrorMessage(err));
      setBusy(false);
    }
  }

  return (
    <section aria-label="King and Queen of the Ring" className="rounded-xl border border-amber-800 bg-panel p-5">
      <h2 className="heading-display text-xl font-semibold">King and Queen of the Ring</h2>
      <p className="mt-1 text-sm text-gray-400">
        Seeded from your biggest names. You book each bout on your own shows, and the winner gains popularity.
      </p>
      {error && <p role="alert" className="mt-2 text-sm text-red-400">{error}</p>}
      <ul className="mt-3 space-y-3">
        {data.crowns.map(crown => (
          <li key={crown.gender} className="flex flex-wrap items-center justify-between gap-3">
            {crown.tournament_id ? (
              <Link className="text-amber-300 underline-offset-4 hover:underline" to={`/tournaments/${crown.tournament_id}`}>
                {crown.name}
              </Link>
            ) : (
              <>
                <span>
                  {crown.name}
                  <span className="block text-sm text-gray-400">
                    {crown.entrants.length ? crown.entrants.join(', ') : 'You need four healthy wrestlers in this division.'}
                  </span>
                </span>
                {crown.entrants.length > 0 && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => { void start(crown); }}
                    className="rounded bg-amber-500 px-3 py-2 text-sm font-semibold text-gray-950 hover:bg-amber-400 disabled:opacity-45"
                  >
                    Start {crown.name}
                  </button>
                )}
              </>
            )}
          </li>
        ))}
      </ul>
    </section>
  );
}
