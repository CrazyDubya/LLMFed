import { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type Campaign } from '../api/client';
import { useGame } from '../context/GameContext';
import { getErrorMessage } from '../utils/errors';

/** The campaign: the chapters behind you, and the door to the next one with who comes along. */
export default function CampaignPanel({ worldId, dayKey }: { worldId: string; dayKey?: string | null }) {
  const { setGame } = useGame();
  const navigate = useNavigate();
  const [campaign, setCampaign] = useState<Campaign | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getCampaign(worldId, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        const found = data?.campaign?.chapters ? data.campaign : null;
        setCampaign(found);
        setPicked(found ? found.followers.slice(0, found.pick).map(f => f.id) : []);
      })
      .catch(() => { if (!controller.signal.aborted) setCampaign(null); });
    return () => controller.abort();
  }, [worldId, dayKey]);

  if (!campaign) return null;
  const { next } = campaign;
  const goOn = async () => {
    setBusy(true);
    setError('');
    try {
      const player = await api.continueCampaign(worldId, picked);
      setGame(player.world_id, player);
      navigate('/promoter');
    } catch (e) {
      setError(getErrorMessage(e));
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="campaign" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <h3 id="campaign" className="font-medium text-white">Campaign, chapter {campaign.chapter} of {campaign.chapters}</h3>
      {campaign.past.length > 0 && (
        <ul className="space-y-0.5 text-xs text-gray-400">
          {campaign.past.map((p, i) => <li key={i}>{p.title}: {p.status === 'won' ? 'won' : 'lost, tried again'}</li>)}
        </ul>
      )}
      {!!campaign.brought.wrestlers?.length && <p className="text-xs text-gray-400">{campaign.brought.wrestlers.join(', ')} came with you.</p>}
      {campaign.complete && <p className="text-green-400">You made it from the bingo hall to the top. That's the whole story.</p>}
      {campaign.next_world_id && <p className="text-xs text-gray-400">The next chapter is open. It's in your list of worlds.</p>}
      {next && campaign.can_continue && (
        <div className="space-y-2 rounded bg-surface p-3">
          <p className="font-medium text-gray-200">{next.title}</p>
          <p className="text-xs text-gray-400">{next.pitch} Goal: {next.goal} in {next.weeks} weeks.</p>
          {campaign.followers.length > 0 && (
            <fieldset>
              <legend className="text-xs text-gray-400">Who comes with you? Up to {campaign.pick}.</legend>
              {campaign.followers.map(f => (
                <label key={f.id} className="flex items-center gap-2">
                  <input type="checkbox" checked={picked.includes(f.id)}
                    disabled={!picked.includes(f.id) && picked.length >= campaign.pick}
                    onChange={() => setPicked(now => now.includes(f.id) ? now.filter(id => id !== f.id) : [...now, f.id])} />
                  {f.name}{f.popularity != null && <span className="text-xs text-gray-500">popularity {f.popularity}</span>}
                </label>
              ))}
            </fieldset>
          )}
          {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
          <button type="button" onClick={() => void goOn()} disabled={busy}
            className="rounded bg-amber-600 px-3 py-1.5 text-sm font-semibold text-black hover:bg-amber-500 disabled:opacity-50">
            {busy ? 'Building the next world…' : next.retry ? 'Try this chapter again' : 'Open the next chapter'}
          </button>
        </div>
      )}
    </section>
  );
}
