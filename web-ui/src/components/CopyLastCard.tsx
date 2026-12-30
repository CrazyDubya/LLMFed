import { useState } from 'react';
import { api, type CardCopyReport } from '../api/client';
import { getErrorMessage } from '../utils/errors';

/** Rebook the promotion's last played card on this show, and say what couldn't be copied. */
export default function CopyLastCard({ showId, onCopied }: { showId: string; onCopied: () => void }) {
  const [busy, setBusy] = useState(false);
  const [report, setReport] = useState<CardCopyReport | null>(null);
  const [error, setError] = useState('');

  const copy = async () => {
    setBusy(true);
    setError('');
    try {
      const r = await api.copyLastCard(showId);
      setReport(r);
      onCopied();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="relative">
      <button type="button" onClick={copy} disabled={busy}
        className="rounded border border-gray-700 px-4 py-2 text-sm text-gray-300 hover:border-gray-500 disabled:opacity-50">
        {busy ? 'Copying…' : "Copy last week's card"}
      </button>
      {(report || error) && (
        <div role="status" className="absolute right-0 z-20 mt-1 w-72 rounded border border-gray-700 bg-panel p-3 text-xs text-gray-300 shadow-lg">
          {error ? <p className="text-red-400">{error}</p> : report && (
            <>
              <p>Copied {report.copied.length} from {report.source_show} ({report.source_date}).</p>
              {report.copied.filter(c => c.note).map(c => <p key={c.label} className="text-amber-300">{c.label}: {c.note}</p>)}
              {report.skipped.length > 0 && (
                <ul className="mt-1 list-disc pl-4 text-gray-400" aria-label="Not copied">
                  {report.skipped.map(s => <li key={s.label}>{s.label}: {s.reason}</li>)}
                </ul>
              )}
            </>
          )}
          <button type="button" onClick={() => { setReport(null); setError(''); }} className="mt-2 text-gray-500 underline">Close</button>
        </div>
      )}
    </div>
  );
}
