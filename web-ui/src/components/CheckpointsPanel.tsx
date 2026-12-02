import { useEffect, useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { api, type SnapshotMeta } from '../api/client';
import { useGame } from '../context/GameContext';
import { getErrorMessage } from '../utils/errors';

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
  const actionInFlight = useRef(false);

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
    if (actionInFlight.current) return;
    actionInFlight.current = true;
    setBusyId(snapshotId);
    setActionError(null);
    try {
      const res = await api.branchFromSnapshot(snapshotId);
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
    <div className="bg-[#12121a] border border-gray-800 rounded-lg p-4">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-gray-300">Checkpoints</h3>
        <span className="text-xs text-gray-500">{checkpoints.length} saved</span>
      </div>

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
          className="w-full bg-[#0f0f14] border border-gray-700 rounded px-2.5 py-1.5 text-sm text-gray-200 placeholder-gray-500 focus:border-amber-500 focus:outline-none"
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
              className="bg-[#0f0f14] border border-gray-800 rounded p-2.5 flex items-center justify-between gap-2"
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
                  disabled={saving || busyId !== null}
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
