import { useRef, useState } from 'react';
import { skipToken, useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useGame } from '../context/GameContext';
import { api, type Player, type PlayerCreateData, type PlayerOptions } from '../api/client';
import { getErrorMessage } from '../utils/errors';

export default function GameSetupPage() {
  const { user, logout } = useAuth();
  const { savedWorldId, savedWorldIds, setGame } = useGame();
  const navigate = useNavigate();
  const { data: savedPlayer, isSuccess: canContinue, isError: saveUnavailable } = useQuery({
    queryKey: ['savedPlayer', user?.id, savedWorldId],
    queryFn: savedWorldId ? () => api.getMyPlayer(savedWorldId) : skipToken,
    retry: false,
  });
  const { data: checkpoints = [] } = useQuery({
    queryKey: ['checkpoints', user?.id],
    queryFn: user ? ({ signal }) => api.listSnapshots(undefined, signal) : skipToken,
    retry: false,
  });
  const { data: watching = [] } = useQuery({
    queryKey: ['watching', user?.id],
    queryFn: user ? ({ signal }) => api.listWatching(signal) : skipToken,
    retry: false,
  });
  const [branchingId, setBranchingId] = useState<string | null>(null);
  const [branchError, setBranchError] = useState('');
  const [openingWorldId, setOpeningWorldId] = useState<string | null>(null);
  const [reopenError, setReopenError] = useState('');
  const branchingInFlight = useRef(false);

  const otherWorldIds = savedWorldIds.filter(id => id !== savedWorldId);
  const worldLabel = (id: string) => {
    const match = checkpoints.find(c => c.world_id === id && c.world_name);
    return match ? match.world_name : `Timeline ${id.slice(0, 8)}`;
  };

  const reopenWorld = async (targetWorldId: string) => {
    if (openingWorldId !== null) return;
    setOpeningWorldId(targetWorldId);
    setReopenError('');
    try {
      const player = await api.getMyPlayer(targetWorldId);
      openGame(targetWorldId, player);
    } catch (err) {
      setReopenError(getErrorMessage(err));
    } finally {
      setOpeningWorldId(null);
    }
  };

  const [step, setStep] = useState<'mode' | 'promoter' | 'wrestler'>('mode');
  const [worldName, setWorldName] = useState('My Wrestling World');
  const [fedName, setFedName] = useState('');
  const [fedDesc, setFedDesc] = useState('');
  const [wrestlerName, setWrestlerName] = useState('');
  const [wrestlerGimmick, setWrestlerGimmick] = useState('');
  const [wrestlerStyle, setWrestlerStyle] = useState('allrounder');
  const [alignment, setAlignment] = useState('face');
  const [shared, setShared] = useState(false);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const [joinWorldId, setJoinWorldId] = useState('');
  const [joinCode, setJoinCode] = useState('');
  const [joinAs, setJoinAs] = useState<'promoter' | 'wrestler' | 'watch'>('promoter');
  const [joinName, setJoinName] = useState('');
  const [joining, setJoining] = useState(false);
  const [joinError, setJoinError] = useState('');

  const joinWorld = async (e: React.FormEvent) => {
    e.preventDefault();
    const worldId = joinWorldId.trim();
    const code = joinCode.trim();
    if (joining || !worldId || !code) return;
    setJoining(true);
    setJoinError('');
    try {
      if (joinAs === 'watch') {
        await api.watchWorld(worldId, code);
        navigate(`/watch/${worldId}`);
        return;
      }
      const data: PlayerCreateData = { world_id: worldId, invite_code: code, player_type: joinAs };
      if (joinAs === 'promoter') data.federation_name = joinName.trim() || 'My Wrestling Federation';
      else data.wrestler_name = joinName.trim() || 'The Rookie';
      const player = await api.createPlayer(data);
      openGame(worldId, player);
    } catch (err) {
      setJoinError(getErrorMessage(err));
    } finally {
      setJoining(false);
    }
  };

  const openGame = (worldId: string, player: Player, extraWorldIds?: string[]) => {
    setGame(worldId, player, extraWorldIds);
    navigate(player.player_type === 'promoter' ? '/promoter' : '/wrestler');
  };

  const openCheckpointBranch = async (snapshotId: string) => {
    if (branchingInFlight.current) return;
    branchingInFlight.current = true;
    setBranchingId(snapshotId);
    setBranchError('');
    try {
      const res = await api.branchFromSnapshot(snapshotId);
      if (!res.player) {
        setBranchError('Branch created, but no playable identity was attached.');
        return;
      }
      openGame(res.world_id, res.player, res.original_world_id ? [res.original_world_id] : undefined);
    } catch (err) {
      setBranchError(getErrorMessage(err));
    } finally {
      branchingInFlight.current = false;
      setBranchingId(null);
    }
  };

  const startGame = async (playerType: 'promoter' | 'wrestler') => {
    setLoading(true);
    setError('');
    try {
      const playerData: PlayerOptions = { player_type: playerType };

      if (playerType === 'promoter') {
        playerData.federation_name = fedName || 'My Wrestling Federation';
        playerData.federation_description = fedDesc;
      } else {
        playerData.wrestler_name = wrestlerName || 'The Rookie';
        playerData.wrestler_gimmick = wrestlerGimmick;
        playerData.wrestler_alignment = alignment;
        playerData.wrestler_style = wrestlerStyle;
      }

      const world = shared ? { name: worldName, is_multiplayer: true, max_players: 4 } : { name: worldName };
      const player = await api.createNewGame({ world, player: playerData });
      openGame(player.world_id, player);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-[#0f0f14] p-8">
      <div className="max-w-2xl mx-auto">
        <div className="flex justify-between items-center mb-8">
          <h1 className="text-3xl font-bold text-amber-400">New Game</h1>
          <div className="flex items-center gap-4">
            <span className="text-gray-400">{user?.username}</span>
            <button onClick={logout} className="text-sm text-gray-500 hover:text-gray-300">Logout</button>
          </div>
        </div>

        {step === 'mode' && savedWorldId && canContinue && (
          <div className="bg-[#1a1a24] rounded-lg p-6 border border-gray-800 mb-6 flex items-center justify-between">
            <h2 className="text-xl text-white">Saved Game</h2>
            <button
              onClick={() => openGame(savedWorldId, savedPlayer)}
              className="px-4 py-2 bg-amber-600 hover:bg-amber-500 text-white font-semibold rounded transition-colors"
            >
              Continue
            </button>
          </div>
        )}
        {step === 'mode' && saveUnavailable && (
          <p role="status" className="text-gray-400 text-sm mb-6">Could not load your saved game.</p>
        )}

        {step === 'mode' && otherWorldIds.length > 0 && (
          <div className="bg-[#1a1a24] rounded-lg p-6 border border-gray-800 mb-6">
            <h2 className="text-xl text-white mb-1">Other Timelines</h2>
            <p className="text-xs text-gray-400 mb-4">
              Return to your original world or switch between previously opened branches.
            </p>
            {reopenError && (
              <p role="alert" className="text-red-400 text-sm mb-3">{reopenError}</p>
            )}
            <ul className="space-y-2">
              {otherWorldIds.map(id => (
                <li
                  key={id}
                  className="bg-[#0f0f14] border border-gray-800 rounded p-3 flex items-center justify-between gap-3"
                >
                  <span className="text-white font-medium truncate">{worldLabel(id)}</span>
                  <button
                    type="button"
                    onClick={() => reopenWorld(id)}
                    disabled={openingWorldId !== null}
                    className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 disabled:bg-gray-900 text-white text-sm font-semibold rounded transition-colors shrink-0"
                  >
                    {openingWorldId === id ? 'Opening...' : 'Reopen'}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {step === 'mode' && checkpoints.length > 0 && (
          <div className="bg-[#1a1a24] rounded-lg p-6 border border-gray-800 mb-6">
            <h2 className="text-xl text-white mb-1">Saved Checkpoints</h2>
            <p className="text-xs text-gray-400 mb-4">
              Reopen a checkpoint in a separate what-if branch without changing your original world.
            </p>
            {branchError && (
              <p role="alert" className="text-red-400 text-sm mb-3">{branchError}</p>
            )}
            <ul className="space-y-2">
              {checkpoints.map(snap => (
                <li
                  key={snap.snapshot_id}
                  className="bg-[#0f0f14] border border-gray-800 rounded p-3 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0">
                    <div className="text-white font-medium truncate">
                      {snap.name || 'Unnamed checkpoint'}
                    </div>
                    <div className="text-xs text-gray-400">
                      {snap.world_name} · {snap.game_date} · Tick {snap.tick}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => openCheckpointBranch(snap.snapshot_id)}
                    disabled={branchingId !== null}
                    className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white text-sm font-semibold rounded transition-colors shrink-0"
                  >
                    {branchingId === snap.snapshot_id ? 'Opening...' : 'Open Branch'}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {step === 'mode' && watching.length > 0 && (
          <div className="bg-[#1a1a24] rounded-lg p-6 border border-gray-800 mb-6">
            <h2 className="text-xl text-white mb-4">Worlds You Watch</h2>
            <ul className="space-y-2">
              {watching.map(w => (
                <li
                  key={w.world_id}
                  className="bg-[#0f0f14] border border-gray-800 rounded p-3 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0">
                    <div className="text-white font-medium truncate">{w.name}</div>
                    <div className="text-xs text-gray-400">{w.current_game_date}</div>
                  </div>
                  <button
                    type="button"
                    onClick={() => navigate(`/watch/${w.world_id}`)}
                    className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-white text-sm font-semibold rounded transition-colors shrink-0"
                  >
                    Watch
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {step === 'mode' && (
          <form
            onSubmit={joinWorld}
            aria-label="Join a shared world"
            className="bg-[#1a1a24] rounded-lg p-6 border border-gray-800 mb-6 space-y-3"
          >
            <div>
              <h2 className="text-xl text-white">Join a Shared World</h2>
              <p className="text-xs text-gray-400">Use the world ID and invite code its host sent you.</p>
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <input
                type="text"
                aria-label="World ID"
                value={joinWorldId}
                onChange={e => setJoinWorldId(e.target.value)}
                className="p-2.5 bg-[#0f0f14] border border-gray-700 rounded text-white text-sm focus:border-amber-500 focus:outline-none"
                placeholder="World ID"
              />
              <input
                type="text"
                aria-label="Invite code"
                value={joinCode}
                onChange={e => setJoinCode(e.target.value)}
                className="p-2.5 bg-[#0f0f14] border border-gray-700 rounded text-white text-sm focus:border-amber-500 focus:outline-none"
                placeholder="Invite code"
              />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
              <select
                aria-label="Join as"
                value={joinAs}
                onChange={e => setJoinAs(e.target.value as 'promoter' | 'wrestler' | 'watch')}
                className="p-2.5 bg-[#0f0f14] border border-gray-700 rounded text-white text-sm focus:border-amber-500 focus:outline-none"
              >
                <option value="promoter">Play as a promoter</option>
                <option value="wrestler">Play as a wrestler</option>
                <option value="watch">Just watch</option>
              </select>
              {joinAs !== 'watch' && (
                <input
                  type="text"
                  aria-label={joinAs === 'promoter' ? 'Federation name' : 'Ring name'}
                  value={joinName}
                  onChange={e => setJoinName(e.target.value)}
                  className="p-2.5 bg-[#0f0f14] border border-gray-700 rounded text-white text-sm focus:border-amber-500 focus:outline-none"
                  placeholder={joinAs === 'promoter' ? 'Federation name' : 'Ring name'}
                />
              )}
            </div>
            {joinError && <p role="alert" className="text-red-400 text-sm">{joinError}</p>}
            <button
              type="submit"
              disabled={joining || !joinWorldId.trim() || !joinCode.trim()}
              className="px-4 py-2 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white text-sm font-semibold rounded transition-colors"
            >
              {joining ? 'Joining...' : joinAs === 'watch' ? 'Start watching' : 'Join world'}
            </button>
          </form>
        )}

        {/* World Name */}
        <div className="bg-[#1a1a24] rounded-lg p-6 border border-gray-800 mb-6">
          <h2 className="text-xl text-white mb-4">World Name</h2>
          <input
            type="text"
            value={worldName}
            onChange={e => setWorldName(e.target.value)}
            className="w-full p-3 bg-[#0f0f14] border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
            placeholder="Name your wrestling world..."
          />
          <label className="mt-3 flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
            <input
              type="checkbox"
              checked={shared}
              onChange={e => setShared(e.target.checked)}
              className="mt-1 accent-amber-500"
            />
            <span>
              Shared world
              <span className="block text-xs text-gray-500">
                Invite up to three friends to run rival promotions or wrestlers, or just watch.
              </span>
            </span>
          </label>
        </div>

        {step === 'mode' && (
          <div className="grid grid-cols-2 gap-6">
            <button
              onClick={() => setStep('promoter')}
              className="bg-[#1a1a24] rounded-lg p-8 border border-gray-800 hover:border-amber-500 transition-colors text-left group"
            >
              <div className="text-4xl mb-4">&#127919;</div>
              <h2 className="text-xl text-white mb-2 group-hover:text-amber-400">Promoter Mode</h2>
              <p className="text-gray-400 text-sm">
                Build a wrestling empire. Book shows, sign talent, create championships,
                and shape storylines. Start from a small indie promotion and grow to global dominance.
              </p>
              <div className="mt-4 text-xs text-gray-500">Management Sim / World Builder</div>
            </button>

            <button
              onClick={() => setStep('wrestler')}
              className="bg-[#1a1a24] rounded-lg p-8 border border-gray-800 hover:border-amber-500 transition-colors text-left group"
            >
              <div className="text-4xl mb-4">&#128170;</div>
              <h2 className="text-xl text-white mb-2 group-hover:text-amber-400">Wrestler Mode</h2>
              <p className="text-gray-400 text-sm">
                Create your character. Train skills, cut promos, form alliances,
                chase championships. Start as an unknown rookie and become a legend.
              </p>
              <div className="mt-4 text-xs text-gray-500">Character RPG / Career Mode</div>
            </button>
          </div>
        )}

        {step === 'promoter' && (
          <div className="bg-[#1a1a24] rounded-lg p-6 border border-gray-800">
            <div className="flex items-center justify-between mb-6">
              <h2 className="text-xl text-white">Create Your Federation</h2>
              <button onClick={() => setStep('mode')} className="text-gray-500 hover:text-gray-300 text-sm">Back</button>
            </div>
            <div className="space-y-4">
              <div>
                <label className="text-sm text-gray-400 block mb-1">Federation Name</label>
                <input
                  type="text"
                  value={fedName}
                  onChange={e => setFedName(e.target.value)}
                  className="w-full p-3 bg-[#0f0f14] border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
                  placeholder="e.g. Apex Pro Wrestling"
                />
              </div>
              <div>
                <label className="text-sm text-gray-400 block mb-1">Description</label>
                <textarea
                  value={fedDesc}
                  onChange={e => setFedDesc(e.target.value)}
                  className="w-full p-3 bg-[#0f0f14] border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none h-24 resize-none"
                  placeholder="A new indie promotion focused on..."
                />
              </div>
              {error && <p className="text-red-400 text-sm">{error}</p>}
              <button
                onClick={() => startGame('promoter')}
                disabled={loading}
                className="w-full py-3 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white font-semibold rounded transition-colors"
              >
                {loading ? 'Creating World...' : 'Start as Promoter'}
              </button>
            </div>
          </div>
        )}

        {step === 'wrestler' && (
          <div className="bg-[#1a1a24] rounded-lg p-6 border border-gray-800">
            <div className="flex items-center justify-between mb-6">
              <h2 className="text-xl text-white">Create Your Wrestler</h2>
              <button onClick={() => setStep('mode')} className="text-gray-500 hover:text-gray-300 text-sm">Back</button>
            </div>
            <div className="space-y-4">
              <div>
                <label className="text-sm text-gray-400 block mb-1">Ring Name</label>
                <input
                  type="text"
                  value={wrestlerName}
                  onChange={e => setWrestlerName(e.target.value)}
                  className="w-full p-3 bg-[#0f0f14] border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
                  placeholder="e.g. Thunder Rose"
                />
              </div>
              <div>
                <label className="text-sm text-gray-400 block mb-1">Gimmick / Character</label>
                <textarea
                  value={wrestlerGimmick}
                  onChange={e => setWrestlerGimmick(e.target.value)}
                  className="w-full p-3 bg-[#0f0f14] border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none h-20 resize-none"
                  placeholder="A fierce competitor who..."
                />
              </div>
              <div className="grid grid-cols-2 gap-4">
                <div>
                  <label className="text-sm text-gray-400 block mb-1">Wrestling Style</label>
                  <select
                    value={wrestlerStyle}
                    onChange={e => setWrestlerStyle(e.target.value)}
                    className="w-full p-3 bg-[#0f0f14] border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
                  >
                    <option value="allrounder">All-Rounder</option>
                    <option value="technical">Technical</option>
                    <option value="brawler">Brawler</option>
                    <option value="highflyer">High-Flyer</option>
                    <option value="powerhouse">Powerhouse</option>
                    <option value="showman">Showman</option>
                  </select>
                </div>
                <div>
                  <label className="text-sm text-gray-400 block mb-1">Alignment</label>
                  <select
                    value={alignment}
                    onChange={e => setAlignment(e.target.value)}
                    className="w-full p-3 bg-[#0f0f14] border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
                  >
                    <option value="face">Face (Fan Favorite)</option>
                    <option value="heel">Heel (Villain)</option>
                    <option value="tweener">Tweener</option>
                  </select>
                </div>
              </div>
              {error && <p className="text-red-400 text-sm">{error}</p>}
              <button
                onClick={() => startGame('wrestler')}
                disabled={loading}
                className="w-full py-3 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white font-semibold rounded transition-colors"
              >
                {loading ? 'Creating World...' : 'Start as Wrestler'}
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
