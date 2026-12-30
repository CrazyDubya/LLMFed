import { useState } from 'react';
import { api, type ExportKind } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { saveText } from '../utils/download';
import { SectionHeading } from './ui';

const FILES: { kind: ExportKind; label: string; about: string; dated: boolean }[] = [
  { kind: 'roster', label: 'Roster', about: 'Signed wrestlers, salary, contract end, titles', dated: false },
  { kind: 'results', label: 'Results', about: 'Every played match with winners and ratings', dated: true },
  { kind: 'shows', label: 'Shows', about: 'Crowds, ratings, gate and PPV buys', dated: true },
];

export default function ExportsPanel({ federationId, federationName }: { federationId: string; federationName?: string }) {
  const [since, setSince] = useState('');
  const [until, setUntil] = useState('');
  const [busy, setBusy] = useState<ExportKind | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const base = (federationName || 'promotion').toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'promotion';

  const download = async (kind: ExportKind, dated: boolean) => {
    setBusy(kind);
    setNote(null);
    try {
      const text = await api.exportCsv(federationId, kind, dated ? { since: since || undefined, until: until || undefined } : {});
      const rows = Math.max(0, text.trim().split('\n').length - 1);
      saveText(text, `${base}-${kind}.csv`, 'text/csv');
      setNote(rows ? `Saved ${rows} row${rows === 1 ? '' : 's'}.` : 'Saved, but there was nothing to list yet.');
    } catch (err) {
      setNote(getErrorMessage(err));
    } finally {
      setBusy(null);
    }
  };

  return (
    <section className="bg-panel rounded-lg p-4" aria-labelledby="exports-heading">
      <SectionHeading id="exports-heading" className="text-sm font-semibold text-gray-300 uppercase tracking-wider mb-2">Spreadsheets</SectionHeading>
      <p className="mb-3 text-xs text-gray-500">CSV files that open in any spreadsheet. Dates narrow results and shows.</p>
      <div className="mb-3 flex flex-wrap gap-3 text-xs text-gray-400">
        <label className="flex items-center gap-1">From
          <input type="date" value={since} onChange={e => setSince(e.target.value)}
            className="rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100" />
        </label>
        <label className="flex items-center gap-1">To
          <input type="date" value={until} onChange={e => setUntil(e.target.value)}
            className="rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100" />
        </label>
      </div>
      <ul className="space-y-2">
        {FILES.map(f => (
          <li key={f.kind} className="flex items-center justify-between gap-3 text-sm">
            <span><span className="text-gray-100">{f.label}</span> <span className="text-xs text-gray-500">{f.about}</span></span>
            <button type="button" onClick={() => download(f.kind, f.dated)} disabled={busy !== null}
              className="rounded bg-gray-800 px-3 py-1 text-xs text-gray-100 hover:bg-gray-700 disabled:opacity-50">
              {busy === f.kind ? 'Saving…' : `Download ${f.label.toLowerCase()}`}
            </button>
          </li>
        ))}
      </ul>
      {note && <p role="status" className="mt-2 text-xs text-gray-400">{note}</p>}
    </section>
  );
}
