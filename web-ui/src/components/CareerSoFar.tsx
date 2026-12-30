import { SectionHeading } from './ui';
import { useEffect, useState } from 'react';
import { api, type CareerMemory, type CareerSoFar as Career } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import ProvenanceBadge from './ProvenanceBadge';

const MAX_MEMORY_CHARS = 420;

function recordText({ wins, losses, draws }: Career['record']) {
  return draws ? `${wins}-${losses}-${draws}` : `${wins}-${losses}`;
}

/**
 * What the wrestler remembers of their career: all-time record, a line per
 * year, and the last twelve months. Memories are written on the 1st of each
 * game month, but the all-time record changes with every match, so this
 * reloads each game day (whenever `dayKey` changes).
 */
export default function CareerSoFar({
  wrestlerId,
  dayKey,
  editable = true,
}: {
  wrestlerId: string;
  dayKey?: string | null;
  editable?: boolean;
}) {
  const [career, setCareer] = useState<Career | 'error' | null>(null);
  const [editingId, setEditingId] = useState<string | null>(null);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getWrestlerCareer(wrestlerId, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        setCareer(data && Array.isArray(data.years) && Array.isArray(data.months) ? data : 'error');
      })
      .catch(() => { if (!controller.signal.aborted) setCareer('error'); });
    return () => controller.abort();
  }, [wrestlerId, dayKey]);

  const startEdit = (item: CareerMemory) => {
    setEditingId(item.id);
    setDraft(item.summary);
    setSaveError(null);
  };

  const cancelEdit = () => {
    setEditingId(null);
    setDraft('');
    setSaveError(null);
  };

  const saveEdit = async (item: CareerMemory) => {
    const trimmed = draft.trim();
    if (!trimmed || saving) return;
    setSaving(true);
    setSaveError(null);
    try {
      const updated = await api.updateWrestlerMemory(wrestlerId, item.id, trimmed);
      setCareer(prev => {
        if (!prev || prev === 'error') return prev;
        const replace = (list: CareerMemory[]) => list.map(m => (m.id === updated.id ? updated : m));
        return { ...prev, years: replace(prev.years), months: replace(prev.months) };
      });
      setEditingId(null);
      setDraft('');
    } catch (err) {
      setSaveError(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const renderMemoryItem = (item: CareerMemory, kind: 'year' | 'month') => {
    const isEditing = editingId === item.id;
    const baseClass = kind === 'year'
      ? `rounded px-4 py-3 text-sm border ${isEditing ? 'border-amber-600/80 bg-surface/90' : 'border-gray-800 bg-surface'}`
      : `border-l-2 pl-3 py-2 pr-3 text-sm ${isEditing ? 'border-amber-500 bg-surface/70 rounded-r' : 'border-amber-700/60'}`;

    return (
      <li key={item.id} className={baseClass}>
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className={kind === 'year' ? 'font-semibold text-gray-200' : 'text-xs font-medium text-gray-400'}>
              {item.label}
            </span>
            <ProvenanceBadge source={item.source} />
          </div>
          {isEditing ? (
            <span className="text-[10px] font-semibold uppercase tracking-wider text-amber-400">Editing</span>
          ) : editable && (
            <button
              type="button"
              onClick={() => startEdit(item)}
              aria-label={`Edit ${item.label} memory`}
              className="px-2 py-0.5 text-[11px] font-semibold uppercase tracking-wide border border-gray-700 text-gray-300 hover:text-white hover:border-amber-500 rounded transition"
            >
              Edit
            </button>
          )}
        </div>

        {isEditing ? (
          <div className="mt-2 space-y-2">
            <textarea
              aria-label={`Summary for ${item.label}`}
              rows={3}
              maxLength={MAX_MEMORY_CHARS}
              value={draft}
              onChange={e => setDraft(e.target.value)}
              className="w-full bg-panel border border-gray-700 focus:border-amber-500 focus:outline-none rounded p-2 text-sm text-gray-100"
            />
            {saveError && <p role="alert" className="text-xs text-red-400">{saveError}</p>}
            <div className="flex items-center justify-between gap-2">
              <span className="text-[11px] text-gray-500 tabular-nums">
                {draft.trim().length}/{MAX_MEMORY_CHARS}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  onClick={cancelEdit}
                  disabled={saving}
                  className="px-2.5 py-1 text-xs uppercase font-semibold border border-gray-700 text-gray-300 hover:text-white rounded"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={() => void saveEdit(item)}
                  disabled={saving || draft.trim().length === 0}
                  className="px-3 py-1 text-xs uppercase font-semibold bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white rounded"
                >
                  {saving ? 'Saving…' : 'Save'}
                </button>
              </div>
            </div>
          </div>
        ) : (
          <p className="mt-1 text-gray-300">{item.summary}</p>
        )}
      </li>
    );
  };

  return (
    <section aria-labelledby="career-so-far" className="mt-6 border-t border-gray-800 pt-5">
      <div className="flex items-center justify-between mb-3">
        <h3 id="career-so-far" className="text-white font-medium">Career so far</h3>
        <span className="text-[10px] font-semibold uppercase tracking-wider text-gray-500">Memory log</span>
      </div>
      {career === null && <p role="status" className="text-sm text-gray-400">Looking back…</p>}
      {career === 'error' && <p role="status" className="text-sm text-gray-400">Your career history is unavailable right now.</p>}
      {career !== null && career !== 'error' && (
        <>
          {career.record.matches > 0 && (
            <p className="mb-3 text-sm text-gray-400">
              All-time record: <span className="font-semibold tabular-nums text-amber-400">{recordText(career.record)}</span>
              {' '}in {career.record.matches} {career.record.matches === 1 ? 'match' : 'matches'}
              {career.record.draws > 0 && <span className="text-gray-500"> (wins, losses, draws)</span>}
            </p>
          )}
          {career.years.length === 0 && career.months.length === 0 ? (
            <p className="text-sm text-gray-400">Nothing to look back on yet. Each month is written up on the 1st.</p>
          ) : (
            <div className="grid gap-4 md:grid-cols-2">
              {career.years.length > 0 && (
                <div>
                  <SectionHeading as="h3" variant="panel" className="mb-2 text-xs uppercase tracking-wide text-gray-500">By year</SectionHeading>
                  <ul className="space-y-2">
                    {career.years.map(year => renderMemoryItem(year, 'year'))}
                  </ul>
                </div>
              )}
              {career.months.length > 0 && (
                <div>
                  <SectionHeading as="h3" variant="panel" className="mb-2 text-xs uppercase tracking-wide text-gray-500">Recent months</SectionHeading>
                  <ul className="space-y-2">
                    {career.months.map(m => renderMemoryItem(m, 'month'))}
                  </ul>
                </div>
              )}
            </div>
          )}
        </>
      )}
    </section>
  );
}
