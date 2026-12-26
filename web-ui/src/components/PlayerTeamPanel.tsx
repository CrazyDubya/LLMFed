import { useEffect, useState } from 'react';
import { api, type PlayerTeamView } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'px-2 py-1 rounded text-xs border border-gray-700 text-gray-200 hover:border-gray-500 disabled:opacity-50';

/** Team up with another player: ask, answer, train together or walk away. */
export default function PlayerTeamPanel({ worldId, wrestlerId, dayKey }: { worldId: string; wrestlerId: string; dayKey?: string | null }) {
  const [view, setView] = useState<PlayerTeamView | null>(null);
  const [partner, setPartner] = useState('');
  const [leaving, setLeaving] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getPlayerTeam(worldId, wrestlerId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.offers)) setView(data); })
      .catch(() => { /* the career still works without it */ });
    return () => controller.abort();
  }, [worldId, wrestlerId, dayKey]);

  // Nothing to show in a world where nobody else plays a wrestler.
  if (!view || (!view.team && view.offers.length === 0 && view.choices.length === 0)) return null;
  const { team, offers, choices } = view;

  const act = async (fn: () => Promise<PlayerTeamView>) => {
    setBusy(true);
    setError('');
    try {
      setView(await fn());
      setLeaving(false);
      setPartner('');
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="player-team" className="mt-6 border-t border-gray-800 pt-5 space-y-3">
      <h3 id="player-team" className="text-white font-medium">Tag partner</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {team && (
        <div className="rounded bg-surface p-3 space-y-2 text-sm text-gray-200">
          <p>{team.name}, with {team.partner}. {team.wins} wins, {team.losses} losses.</p>
          <p className="text-xs text-gray-400">
            Chemistry {team.chemistry} of 100. {team.with_player && 'The better it is, the likelier your calls work.'}
          </p>
          {team.with_player && (
            <div className="flex flex-wrap gap-2">
              <button type="button" className={button} disabled={busy || !!team.can_train_from}
                onClick={() => void act(() => api.trainTeam(worldId, wrestlerId))}>
                {team.can_train_from ? `Train together again from ${team.can_train_from}` : 'Train together'}
              </button>
              {leaving ? (
                <>
                  <button type="button" className={button} disabled={busy}
                    onClick={() => void act(() => api.leaveTeam(worldId, wrestlerId))}>Yes, end the team</button>
                  <button type="button" className={button} onClick={() => setLeaving(false)}>Stay</button>
                </>
              ) : <button type="button" className={button} onClick={() => setLeaving(true)}>Leave the team</button>}
            </div>
          )}
        </div>
      )}
      {offers.map(o => (
        <div key={o.id} className="flex flex-wrap items-center gap-2 text-sm text-gray-200">
          <span>{o.yours ? `You asked ${o.to} to team up.` : `${o.from} wants to team up with you.`}</span>
          {!o.yours && <button type="button" className={button} disabled={busy}
            onClick={() => void act(() => api.answerPartner(worldId, wrestlerId, o.id, true))}>Team up</button>}
          <button type="button" className={button} disabled={busy}
            onClick={() => void act(() => api.answerPartner(worldId, wrestlerId, o.id, false))}>{o.yours ? 'Take it back' : 'No thanks'}</button>
        </div>
      ))}
      {!team && !offers.some(o => o.yours) && choices.length > 0 && (
        <div className="space-y-2">
          <label className="block text-xs text-gray-400" htmlFor="team-partner">Ask another player to team up</label>
          <div className="flex flex-wrap gap-2">
            <select id="team-partner" value={partner} onChange={e => setPartner(e.target.value)}
              className="rounded bg-panel border border-gray-700 px-2 py-1 text-xs text-gray-200">
              <option value="">Pick someone</option>
              {choices.map(c => <option key={c.wrestler_id} value={c.wrestler_id} disabled={!!c.why_not}>{c.name}</option>)}
            </select>
            <button type="button" className={button} disabled={busy || !partner}
              onClick={() => void act(() => api.askPartner(worldId, wrestlerId, partner))}>Ask</button>
          </div>
          {choices.filter(c => c.why_not).map(c => <p key={c.wrestler_id} className="text-xs text-gray-500">{c.name}: {c.why_not}</p>)}
        </div>
      )}
    </section>
  );
}
