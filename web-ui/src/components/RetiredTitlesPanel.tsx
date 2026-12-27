import { useEffect, useState } from 'react';
import { api, type RetiredTitle } from '../api/client';
import { getErrorMessage } from '../utils/errors';

interface RetiredTitlesPanelProps {
  federationId: string;
  /** Changes when a title is retired elsewhere on the page, so the list is read again. */
  refreshKey?: string | number;
  /** Called after a title comes back, so the active titles are read again. */
  onRevived?: () => void;
}

/** Titles the promotion has put away, each with its last champion, and a way to bring one back. */
export default function RetiredTitlesPanel({ federationId, refreshKey, onRevived }: RetiredTitlesPanelProps) {
  const [titles, setTitles] = useState<RetiredTitle[]>([]);
  const [busy, setBusy] = useState('');
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getRetiredTitles(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted) setTitles(Array.isArray(data?.titles) ? data.titles : []); })
      .catch(() => { if (!controller.signal.aborted) setTitles([]); });
    return () => controller.abort();
  }, [federationId, refreshKey]);

  if (titles.length === 0) return null;

  const revive = async (id: string) => {
    if (busy) return;
    setBusy(id);
    setError('');
    try {
      await api.reviveTitle(federationId, id);
      setTitles(ts => ts.filter(t => t.championship_id !== id));
      onRevived?.();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy('');
    }
  };

  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="retired-titles-heading">
      <h3 id="retired-titles-heading" className="text-sm font-semibold text-gray-300">Retired titles</h3>
      <ul className="space-y-1">
        {titles.map(t => (
          <li key={t.championship_id} className="flex items-center justify-between gap-2 text-sm" data-testid="retired-title">
            <span className="text-gray-300">
              {t.name} <span className="text-gray-500">
                · retired {t.retired_on}{t.last_champion ? ` · last champion ${t.last_champion}` : ''} · {t.reigns} reign{t.reigns === 1 ? '' : 's'}
              </span>
            </span>
            <button type="button" disabled={Boolean(busy)} onClick={() => revive(t.championship_id)}
              className="px-2 py-0.5 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40">
              Bring back
            </button>
          </li>
        ))}
      </ul>
      <p className="text-xs text-gray-500">A title comes back vacant, and its next champion joins the same history.</p>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
