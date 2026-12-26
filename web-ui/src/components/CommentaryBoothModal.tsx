import { useEffect, useState } from 'react';
import { api, type CommentaryTeam } from '../api/client';
import { getErrorMessage } from '../utils/errors';

interface CommentaryBoothModalProps {
  federationId: string;
  open: boolean;
  onClose: () => void;
  onSaved?: (team: CommentaryTeam) => void;
}

const DEFAULT_PBP_STYLES: CommentaryTeam['pbp']['style'][] = ['measured', 'excitable', 'old-school'];
const DEFAULT_COLOR_STYLES: CommentaryTeam['color']['style'][] = ['analytical', 'bombastic', 'dry'];
const DEFAULT_LEANS: CommentaryTeam['color']['lean'][] = ['heel', 'face'];

function formatLabel(value: string): string {
  return value.replaceAll('-', ' ').replace(/^./, c => c.toUpperCase());
}

/** Modal for promoters to customize their federation's play-by-play and color commentary booth. */
export default function CommentaryBoothModal({
  federationId,
  open,
  onClose,
  onSaved,
}: CommentaryBoothModalProps) {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [pbpName, setPbpName] = useState('');
  const [pbpStyle, setPbpStyle] = useState<CommentaryTeam['pbp']['style']>('measured');
  const [colorName, setColorName] = useState('');
  const [colorStyle, setColorStyle] = useState<CommentaryTeam['color']['style']>('analytical');
  const [colorLean, setColorLean] = useState<CommentaryTeam['color']['lean']>('heel');

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    api.getCommentaryTeam(federationId, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        setPbpName(data.team.pbp.name);
        setPbpStyle(data.team.pbp.style);
        setColorName(data.team.color.name);
        setColorStyle(data.team.color.style);
        setColorLean(data.team.color.lean);
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(getErrorMessage(err));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [open, federationId]);

  if (!open) return null;

  const canSave = !loading && !saving && pbpName.trim().length > 0 && colorName.trim().length > 0;

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSave) return;
    setSaving(true);
    setError(null);
    try {
      const saved = await api.updateCommentaryTeam(federationId, {
        pbp: { name: pbpName.trim(), style: pbpStyle },
        color: { name: colorName.trim(), style: colorStyle, lean: colorLean },
      });
      onSaved?.(saved.team);
      onClose();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const fieldClass = 'w-full bg-surface border border-gray-700 focus:border-amber-500 focus:outline-none text-gray-100 text-sm px-3 py-2 rounded';
  const labelClass = 'block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1';

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/70 p-4"
      role="dialog"
      aria-modal="true"
      aria-labelledby="commentary-booth-modal-title"
    >
      <div className="w-full max-w-lg bg-panel border border-gray-800 rounded-lg shadow-2xl overflow-hidden">
        <div className="flex items-center justify-between px-5 py-4 border-b border-gray-800 bg-surface">
          <div>
            <h2 id="commentary-booth-modal-title" className="text-base font-bold uppercase tracking-wide text-white">
              Edit Commentary Booth
            </h2>
            <p className="text-xs text-gray-400">Changes apply to subsequent shows called for your federation.</p>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close modal"
            className="px-2 py-1 text-gray-400 hover:text-white border border-gray-700 rounded text-xs"
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit} className="p-5 space-y-4">
          {error && (
            <p role="alert" className="p-2.5 bg-red-900/30 border border-red-800 rounded text-xs text-red-400">
              {error}
            </p>
          )}
          {loading ? (
            <p className="text-sm text-gray-400">Loading commentary booth…</p>
          ) : (
            <>
              <fieldset className="space-y-3 border border-gray-800 rounded p-3.5 bg-surface/40">
                <legend className="px-1 text-xs font-semibold uppercase tracking-wider text-sky-300">
                  Play-by-play announcer
                </legend>
                <div>
                  <label htmlFor="booth-pbp-name" className={labelClass}>Name</label>
                  <input
                    id="booth-pbp-name"
                    type="text"
                    required
                    maxLength={60}
                    value={pbpName}
                    onChange={e => setPbpName(e.target.value)}
                    placeholder="Vance Mercer"
                    className={fieldClass}
                  />
                </div>
                <div>
                  <label htmlFor="booth-pbp-style" className={labelClass}>Style</label>
                  <select
                    id="booth-pbp-style"
                    value={pbpStyle}
                    onChange={e => setPbpStyle(e.target.value as CommentaryTeam['pbp']['style'])}
                    className={fieldClass}
                  >
                    {DEFAULT_PBP_STYLES.map(s => (
                      <option key={s} value={s}>{formatLabel(s)}</option>
                    ))}
                  </select>
                </div>
              </fieldset>

              <fieldset className="space-y-3 border border-gray-800 rounded p-3.5 bg-surface/40">
                <legend className="px-1 text-xs font-semibold uppercase tracking-wider text-purple-300">
                  Color commentator
                </legend>
                <div>
                  <label htmlFor="booth-color-name" className={labelClass}>Name</label>
                  <input
                    id="booth-color-name"
                    type="text"
                    required
                    maxLength={60}
                    value={colorName}
                    onChange={e => setColorName(e.target.value)}
                    placeholder="Bobby Briggs"
                    className={fieldClass}
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label htmlFor="booth-color-style" className={labelClass}>Style</label>
                    <select
                      id="booth-color-style"
                      value={colorStyle}
                      onChange={e => setColorStyle(e.target.value as CommentaryTeam['color']['style'])}
                      className={fieldClass}
                    >
                      {DEFAULT_COLOR_STYLES.map(s => (
                        <option key={s} value={s}>{formatLabel(s)}</option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label htmlFor="booth-color-lean" className={labelClass}>Lean</label>
                    <select
                      id="booth-color-lean"
                      value={colorLean}
                      onChange={e => setColorLean(e.target.value as CommentaryTeam['color']['lean'])}
                      className={fieldClass}
                    >
                      {DEFAULT_LEANS.map(l => (
                        <option key={l} value={l}>{formatLabel(l)}</option>
                      ))}
                    </select>
                  </div>
                </div>
              </fieldset>
            </>
          )}

          <div className="pt-2 flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 bg-surface border border-gray-700 text-gray-300 hover:text-white text-xs font-semibold uppercase tracking-wide rounded"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={!canSave}
              className="px-4 py-2 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white text-xs font-semibold uppercase tracking-wide rounded"
            >
              {saving ? 'Saving…' : 'Save booth'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
