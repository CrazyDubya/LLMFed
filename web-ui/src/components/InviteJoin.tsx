import { useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { ApiError, api, type InvitePreview, type Player, type PlayerCreateData, type PlayerType } from '../api/client';
import { useGame } from '../context/GameContext';
import { getErrorMessage } from '../utils/errors';
import { Button, Skeleton, inputClass } from './ui';

const CLOSED: Record<Exclude<InvitePreview['state'], 'open'>, string> = {
  used: 'This invite has already been used. Ask the host for a new one.',
  expired: 'This invite has expired. Ask the host for a new one.',
  revoked: 'The host cancelled this invite. Ask them for a new one.',
};

/**
 * Join or watch a world from one invite code: shows which world the code
 * opens, then lets you play in it or watch it, as the invite allows.
 */
export default function InviteJoin({ code }: { code: string }) {
  const navigate = useNavigate();
  const { setGame } = useGame();
  const { data: invite, error, isPending } = useQuery({
    queryKey: ['invitePreview', code],
    queryFn: ({ signal }) => api.previewInvite(code, signal),
    retry: false,
  });
  const [as, setAs] = useState<PlayerType>('promoter');
  const [name, setName] = useState('');
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState('');

  const openGame = (worldId: string, player: Player) => {
    setGame(worldId, player);
    navigate(`/${player.player_type}`);
  };

  const act = async (work: () => Promise<void>) => {
    if (busy) return;
    setBusy(true);
    setActionError('');
    try {
      await work();
    } catch (err) {
      setActionError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  if (isPending) return <Skeleton label="Looking up the invite" />;
  if (error || !invite) {
    const missing = error instanceof ApiError && error.status === 404;
    return (
      <p role="alert" className="text-red-400 text-sm">
        {missing ? "That invite link doesn't match any world. Check it with the host." : getErrorMessage(error)}
      </p>
    );
  }

  const heading = (
    <div>
      <h2 className="heading-display text-xl text-white">{invite.world_name}</h2>
      <p className="text-xs text-gray-400">
        {invite.role === 'watch' ? 'An invite to watch this world.' : 'An invite to play in this world.'}
        {invite.current_game_date && <> It's {invite.current_game_date} there.</>}
      </p>
    </div>
  );

  if (invite.you) {
    const watching = invite.you === 'watching';
    return (
      <div className="space-y-3">
        {heading}
        <p className="text-sm text-gray-300">
          {watching ? "You're already watching this world." : "You're already in this world."}
        </p>
        {actionError && <p role="alert" className="text-red-400 text-sm">{actionError}</p>}
        <Button
          disabled={busy}
          onClick={() => watching
            ? navigate(`/watch/${invite.world_id}`)
            : act(async () => openGame(invite.world_id, await api.getMyPlayer(invite.world_id)))}
        >
          {watching ? 'Watch it' : busy ? 'Opening...' : 'Open it'}
        </Button>
      </div>
    );
  }

  if (invite.state !== 'open') {
    return (
      <div className="space-y-3">
        {heading}
        <p role="alert" className="text-sm text-amber-300">{CLOSED[invite.state]}</p>
      </div>
    );
  }

  if (invite.role === 'watch') {
    return (
      <div className="space-y-3">
        {heading}
        <p className="text-sm text-gray-300">Watchers follow the shows and the news but play no part.</p>
        {actionError && <p role="alert" className="text-red-400 text-sm">{actionError}</p>}
        <Button
          disabled={busy}
          onClick={() => act(async () => {
            await api.watchWorld(invite.world_id, invite.code);
            navigate(`/watch/${invite.world_id}`);
          })}
        >
          {busy ? 'Joining...' : 'Start watching'}
        </Button>
      </div>
    );
  }

  const nameLabel = as === 'promoter' ? 'Federation name' : as === 'manager' ? 'Your name' : 'Ring name';
  return (
    <form
      aria-label={`Join ${invite.world_name}`}
      className="space-y-3"
      onSubmit={e => {
        e.preventDefault();
        void act(async () => {
          const data: PlayerCreateData = { world_id: invite.world_id, invite_code: invite.code, player_type: as };
          if (as === 'promoter') data.federation_name = name.trim() || 'My Wrestling Federation';
          else if (as === 'manager') data.manager_name = name.trim() || 'The Agent';
          else data.wrestler_name = name.trim() || 'The Rookie';
          openGame(invite.world_id, await api.createPlayer(data));
        });
      }}
    >
      {heading}
      <fieldset className="flex flex-wrap gap-2">
        <legend className="sr-only">Play as</legend>
        {(['promoter', 'wrestler', 'manager'] as const).map(kind => (
          <label
            key={kind}
            className={`flex min-h-11 cursor-pointer items-center gap-2 rounded border px-3 py-2 text-sm ${
              as === kind ? 'border-amber-500 text-white' : 'border-gray-700 text-gray-300'
            }`}
          >
            <input
              type="radio"
              name="join-as"
              value={kind}
              checked={as === kind}
              onChange={() => setAs(kind)}
              className="accent-amber-600"
            />
            {kind === 'promoter' ? 'Run a promotion' : kind === 'wrestler' ? 'Play a wrestler' : 'Manage wrestlers'}
          </label>
        ))}
      </fieldset>
      <div>
        <label htmlFor="join-name" className="block text-sm text-gray-400 mb-1">{nameLabel}</label>
        <input
          id="join-name"
          type="text"
          value={name}
          onChange={e => setName(e.target.value)}
          className={inputClass}
          placeholder={as === 'promoter' ? 'My Wrestling Federation' : as === 'manager' ? 'The Agent' : 'The Rookie'}
        />
      </div>
      {actionError && <p role="alert" className="text-red-400 text-sm">{actionError}</p>}
      <Button type="submit" disabled={busy}>{busy ? 'Joining...' : 'Join world'}</Button>
    </form>
  );
}
