import { useCallback, useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type BranchSeedChoice, type BranchSeedMode, type SnapshotMeta, type TapeSize } from '../api/client';
import { useGame } from '../context/GameContext';
import { getErrorMessage } from '../utils/errors';
import { parseSeedInput } from '../utils/seed';
import TimelineCompareDrawer from './TimelineCompareDrawer';
import DreamMatchDrawer from './DreamMatchDrawer';

interface CheckpointsPanelProps {
  worldId: string;
}

export default function CheckpointsPanel({ worldId }: CheckpointsPanelProps) {
  const { setGame } = useGame();
  const navigate = useNavigate();
  const [loaded, setLoaded] = useState<{
    worldId: string | null;
    items: SnapshotMeta[];
    error: string | null;
  }>({ worldId: null, items: [], error: null });
  const [name, setName] = useState('');
  const [saving, setSaving] = useState(false);
  const [busyId, setBusyId] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [seedInfo, setSeedInfo] = useState<{ worldId: string | null; seed: number | null }>(
    { worldId: null, seed: null },
  );
  const [seedMode, setSeedMode] = useState<BranchSeedMode>('replay');
  const [seedText, setSeedText] = useState('');
  const actionInFlight = useRef(false);
  const compareButtonRef = useRef<HTMLButtonElement>(null);
  const [comparing, setComparing] = useState(false);
  const [dreaming, setDreaming] = useState(false);
  const [tape, setTape] = useState<{ worldId: string | null; size: TapeSize | null }>(
    { worldId: null, size: null },
  );

  const loading = loaded.worldId !== worldId;
  const checkpoints = loaded.worldId === worldId ? loaded.items : [];
  const error = actionError ?? (loaded.worldId === worldId ? loaded.error : null);

  useEffect(() => {
    const controller = new AbortController();
    api.listSnapshots(worldId, controller.signal)
      .then(list => {
        if (!controller.signal.aborted) {
          setLoaded({ worldId, items: list, error: null });
          setActionError(null);
        }
      })
      .catch(err => {
        if (!controller.signal.aborted) {
          setLoaded({
            worldId,
            items: [],
            error: `Could not load checkpoints: ${getErrorMessage(err)}`,
          });
        }
      });
    return () => controller.abort();
  }, [worldId]);

  useEffect(() => {
    const controller = new AbortController();
    api.getWorld(worldId, controller.signal)
      .then(world => {
        if (controller.signal.aborted) return;
        const seed = world?.world_config?.seed;
        setSeedInfo({ worldId, seed: typeof seed === 'number' ? seed : null });
      })
      .catch(() => {
        // The seed is a detail; checkpoints still work without it.
      });
    return () => controller.abort();
  }, [worldId]);

  useEffect(() => {
    const controller = new AbortController();
    api.getTapeSize(worldId, controller.signal)
      .then(size => {
        if (!controller.signal.aborted && typeof size?.replies === 'number') {
          setTape({ worldId, size });
        }
      })
      .catch(() => {
        // The tape size is a detail; checkpoints still work without it.
      });
    return () => controller.abort();
  }, [worldId]);

  const closeCompare = useCallback(() => setComparing(false), []);
  const closeDream = useCallback(() => setDreaming(false), []);
  const tapeSize = tape.worldId === worldId ? tape.size : null;

  const worldSeed = seedInfo.worldId === worldId ? seedInfo.seed : null;
  const parsedSeed = parseSeedInput(seedText);
  const seedChoice: BranchSeedChoice = seedMode === 'alternate'
    ? { mode: 'alternate', ...(parsedSeed.seed !== undefined ? { seed: parsedSeed.seed } : {}) }
    : { mode: 'replay' };
  const canBranch = seedMode === 'replay' || parsedSeed.valid;

  const trimmedName = name.trim();
  const canSave = trimmedName.length > 0 && trimmedName.length <= 100 && !saving && busyId === null;

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSave || actionInFlight.current) return;
    actionInFlight.current = true;
    setSaving(true);
    setActionError(null);
    try {
      const created = await api.createSnapshot(worldId, trimmedName);
      setName('');
      setLoaded(prev => ({
        worldId,
        error: null,
        items: [
          created,
          ...(prev.worldId === worldId ? prev.items.filter(c => c.snapshot_id !== created.snapshot_id) : []),
        ],
      }));
    } catch (err) {
      setActionError(`Could not save checkpoint: ${getErrorMessage(err)}`);
    } finally {
      actionInFlight.current = false;
      setSaving(false);
    }
  };

  const handleOpenBranch = async (snapshotId: string) => {
    if (actionInFlight.current || !canBranch) return;
    actionInFlight.current = true;
    setBusyId(snapshotId);
    setActionError(null);
    try {
      const res = await api.branchFromSnapshot(snapshotId, undefined, seedChoice);
      if (!res.player) {
        setActionError('Branch created, but no playable identity was attached.');
        return;
      }
      setGame(res.world_id, res.player, res.original_world_id ? [res.original_world_id] : undefined);
      navigate(res.player.player_type === 'promoter' ? '/promoter' : '/wrestler');
    } catch (err) {
      setActionError(`Could not open branch: ${getErrorMessage(err)}`);
    } finally {
      actionInFlight.current = false;
      setBusyId(null);
    }
  };

  const handleDelete = async (snapshotId: string) => {
    if (actionInFlight.current) return;
    actionInFlight.current = true;
    setBusyId(snapshotId);
    setActionError(null);
    try {
      await api.deleteSnapshot(snapshotId);
      setLoaded(prev => ({
        worldId: prev.worldId,
        error: prev.error,
        items: prev.worldId === worldId ? prev.items.filter(c => c.snapshot_id !== snapshotId) : [],
      }));
    } catch (err) {
      setActionError(`Could not delete checkpoint: ${getErrorMessage(err)}`);
    } finally {
      actionInFlight.current = false;
      setBusyId(null);
    }
  };

  return (
    <div className="bg-inset border border-gray-800 rounded-lg p-4">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-gray-300">Checkpoints</h3>
        <div className="flex items-center gap-2">
          <span className="text-xs text-gray-500">{checkpoints.length} saved</span>
          <button
            ref={compareButtonRef}
            type="button"
            onClick={() => setComparing(true)}
            className="px-2 py-1 border border-gray-700 hover:border-amber-600 text-gray-300 text-xs rounded transition"
          >
            Compare timelines
          </button>
          <button
            type="button"
            onClick={() => setDreaming(true)}
            className="px-2 py-1 border border-gray-700 hover:border-amber-600 text-gray-300 text-xs rounded transition"
          >
            Dream match
          </button>
        </div>
      </div>

      {comparing && <TimelineCompareDrawer worldId={worldId} onClose={closeCompare} returnFocusRef={compareButtonRef} />}
      {dreaming && <DreamMatchDrawer worldId={worldId} onClose={closeDream} />}

      {worldSeed !== null && (
        <p data-testid="world-seed" className="text-xs text-gray-500 mb-3">
          World seed <span className="text-gray-300 font-mono">{worldSeed}</span>. The same seed
          and the same choices give the same world, AI storytelling included.
        </p>
      )}

      {tapeSize && tapeSize.replies > 0 && (
        <p data-testid="llm-tape-size" className="text-xs text-gray-500 mb-3">
          Kept for replays: {tapeSize.replies} AI {tapeSize.replies === 1 ? 'reply' : 'replies'} from{' '}
          {tapeSize.days} {tapeSize.days === 1 ? 'day' : 'days'} ({formatKb(tapeSize.text_bytes)}). Days before
          your oldest checkpoint are let go.
        </p>
      )}

      <form onSubmit={handleSave} className="space-y-2 mb-3">
        <label htmlFor="checkpoint-name-input" className="sr-only">
          Checkpoint name
        </label>
        <input
          id="checkpoint-name-input"
          type="text"
          maxLength={100}
          value={name}
          onChange={e => setName(e.target.value)}
          aria-describedby="checkpoint-name-help"
          placeholder="e.g. Before SummerSlam"
          className="w-full bg-surface border border-gray-700 rounded px-2.5 py-1.5 text-sm text-gray-200 placeholder-gray-500 focus:border-amber-500 focus:outline-none"
        />
        <p id="checkpoint-name-help" className="text-xs text-gray-500">
          Name a checkpoint (1-100 chars) to reopen later as a what-if branch.
        </p>
        <button
          type="submit"
          disabled={!canSave}
          className="w-full px-3 py-1.5 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-800 disabled:text-gray-500 text-white text-sm font-medium rounded transition"
        >
          {saving ? 'Saving...' : 'Save Checkpoint'}
        </button>
      </form>

      {checkpoints.length > 0 && (
        <fieldset className="mb-3 space-y-1.5">
          <legend className="text-xs text-gray-400 mb-1">When you open a branch</legend>
          <label className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
            <input
              type="radio"
              name={`branch-seed-${worldId}`}
              value="replay"
              checked={seedMode === 'replay'}
              onChange={() => setSeedMode('replay')}
              className="mt-1 accent-amber-500"
            />
            <span>
              Replay with the same seed
              <span className="block text-xs text-gray-500">
                With the same choices, the days after the checkpoint go as they did. AI replies are read
                back, not asked again, so they match and cost nothing.
              </span>
            </span>
          </label>
          <label className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
            <input
              type="radio"
              name={`branch-seed-${worldId}`}
              value="alternate"
              checked={seedMode === 'alternate'}
              onChange={() => setSeedMode('alternate')}
              className="mt-1 accent-amber-500"
            />
            <span>
              Try a new seed
              <span className="block text-xs text-gray-500">The days after the checkpoint go differently.</span>
            </span>
          </label>
          {seedMode === 'alternate' && (
            <div className="pl-6">
              <label htmlFor={`branch-seed-input-${worldId}`} className="sr-only">New seed</label>
              <input
                id={`branch-seed-input-${worldId}`}
                type="text"
                inputMode="numeric"
                value={seedText}
                onChange={e => setSeedText(e.target.value)}
                placeholder="Random"
                aria-invalid={!parsedSeed.valid}
                aria-describedby={`branch-seed-help-${worldId}`}
                className="w-full bg-surface border border-gray-700 rounded px-2.5 py-1.5 text-sm text-gray-200 placeholder-gray-500 focus:border-amber-500 focus:outline-none"
              />
              <p id={`branch-seed-help-${worldId}`} className="text-xs text-gray-500 mt-1">
                {parsedSeed.valid
                  ? 'Leave empty for a random seed, or enter one to reuse later.'
                  : 'Enter a whole number of 0 or more, or leave it empty.'}
              </p>
            </div>
          )}
        </fieldset>
      )}

      {error && (
        <div role="alert" className="mb-3 p-2 bg-red-900/20 border border-red-800/50 rounded text-xs text-red-400">
          {error}
        </div>
      )}

      {loading ? (
        <p className="text-xs text-gray-500">Loading checkpoints...</p>
      ) : checkpoints.length === 0 ? (
        <p className="text-xs text-gray-500">
          No checkpoints yet. Save one before a risky booking decision.
        </p>
      ) : (
        <ul className="space-y-2 max-h-56 overflow-y-auto">
          {checkpoints.map(snap => (
            <li
              key={snap.snapshot_id}
              className="bg-surface border border-gray-800 rounded p-2.5 flex items-center justify-between gap-2"
            >
              <div className="min-w-0">
                <div className="text-sm text-gray-200 font-medium truncate">
                  {snap.name || 'Unnamed checkpoint'}
                </div>
                <div className="text-xs text-gray-500">
                  {snap.game_date} · Tick {snap.tick}
                </div>
              </div>
              <div className="flex items-center gap-1.5 shrink-0">
                <button
                  type="button"
                  onClick={() => handleOpenBranch(snap.snapshot_id)}
                  disabled={saving || busyId !== null || !canBranch}
                  className="px-2 py-1 bg-amber-900/50 hover:bg-amber-800/70 disabled:opacity-50 text-amber-300 text-xs rounded transition"
                >
                  {busyId === snap.snapshot_id ? 'Opening...' : 'Open Branch'}
                </button>
                <button
                  type="button"
                  onClick={() => handleDelete(snap.snapshot_id)}
                  disabled={saving || busyId !== null}
                  className="px-2 py-1 border border-gray-700 hover:border-red-700 text-gray-400 hover:text-red-300 disabled:opacity-50 text-xs rounded transition"
                >
                  Delete
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function formatKb(bytes: number): string {
  if (bytes < 1024) return `${bytes} bytes`;
  return `${(bytes / 1024).toFixed(bytes < 10 * 1024 ? 1 : 0)} KB`;
}
