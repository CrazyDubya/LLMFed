import { useEffect, useId, useRef, useState } from 'react';
import {
  api,
  type FederationFinances,
  type RelatedTimeline,
  type TimelineComparison,
  type TimelineRecord,
} from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { ColHeader, DataTable, RowHeader, TableBody, TableCell, TableHead } from './ui';

interface TimelineCompareDrawerProps {
  worldId: string;
  onClose: () => void;
}

const record = (r: TimelineRecord) => `${r.wins}-${r.losses}${r.draws ? `-${r.draws}` : ''}`;

const money = (n: number) => `$${Math.round(n).toLocaleString('en-US')}`;

function finances(f: FederationFinances | null) {
  if (!f) return 'Not in this timeline';
  return `${money(f.budget)} · momentum ${Math.round(f.momentum)} · ${f.market_share.toFixed(1)}% share`;
}

function Section({ title, headingId, children }: { title: string; headingId?: string; children: React.ReactNode }) {
  return (
    <section className="space-y-1.5">
      <h4 id={headingId} className="text-xs font-semibold uppercase tracking-wide text-gray-400">{title}</h4>
      {children}
    </section>
  );
}

function SideBySide({ a, b, labels }: { a: React.ReactNode; b: React.ReactNode; labels: [string, string] }) {
  return (
    <div className="grid grid-cols-2 gap-3 text-sm">
      <div className="min-w-0">
        <div className="text-xs text-amber-300 truncate">{labels[0]}</div>
        {a}
      </div>
      <div className="min-w-0">
        <div className="text-xs text-sky-300 truncate">{labels[1]}</div>
        {b}
      </div>
    </div>
  );
}

export function ComparisonView({ result }: { result: TimelineComparison }) {
  const recordsHeadingId = useId();
  const [copied, setCopied] = useState<'idle' | 'done' | 'failed'>('idle');
  const labels: [string, string] = [result.world_a.name, result.world_b.name];
  const first = result.first_divergence;
  const changedTitles = result.champions.filter(c => !c.same);

  const copyRecap = async () => {
    try {
      await navigator.clipboard.writeText(result.recap);
      setCopied('done');
    } catch {
      setCopied('failed');
    }
  };

  return (
    <div className="space-y-4" data-testid="timeline-comparison">
      {result.warnings.map(w => (
        <p key={w} role="note" className="p-2 bg-yellow-900/20 border border-yellow-800/50 rounded text-xs text-yellow-300">
          {w}
        </p>
      ))}

      <p className="text-sm text-gray-300">
        {result.split_date
          ? <>These timelines split on <span className="text-gray-100">{result.split_date}</span>.</>
          : 'No split date is recorded, so this covers their whole history.'}
      </p>

      <Section title="First different result">
        {first ? (
          <>
            <p className="text-sm text-gray-200">
              {first.date}, {first.show}
              {first.kind === 'card' ? ' (a different card)' : ''}
            </p>
            <SideBySide
              labels={labels}
              a={<p className="text-gray-300">{first.a ?? 'No such match'}</p>}
              b={<p className="text-gray-300">{first.b ?? 'No such match'}</p>}
            />
          </>
        ) : (
          <p className="text-sm text-gray-400">Every match since the split has gone the same way.</p>
        )}
      </Section>

      <Section title="Champions">
        {changedTitles.length === 0 ? (
          <p className="text-sm text-gray-400">Every champion is the same in both.</p>
        ) : (
          <ul className="space-y-1.5">
            {changedTitles.map(c => (
              <li key={c.title} className="bg-surface border border-gray-800 rounded p-2">
                <div className="text-sm text-gray-200">{c.title}</div>
                <SideBySide
                  labels={labels}
                  a={<p className="text-gray-300">{c.in_a ? (c.a ?? 'Vacant') : 'Not in this timeline'}</p>}
                  b={<p className="text-gray-300">{c.in_b ? (c.b ?? 'Vacant') : 'Not in this timeline'}</p>}
                />
              </li>
            ))}
          </ul>
        )}
        {result.champions.length > changedTitles.length && changedTitles.length > 0 && (
          <p className="text-xs text-gray-500">
            {result.champions.length - changedTitles.length} other titles have the same champion.
          </p>
        )}
      </Section>

      <Section title="Title changes since the split">
        <SideBySide
          labels={labels}
          a={<p className="text-gray-300">{result.title_changes.a.length}</p>}
          b={<p className="text-gray-300">{result.title_changes.b.length}</p>}
        />
      </Section>

      <Section title="Most popular">
        <SideBySide
          labels={labels}
          a={<ol className="text-gray-300 list-decimal pl-4">{result.most_popular.a.slice(0, 5).map(w => <li key={w.name}>{w.name}</li>)}</ol>}
          b={<ol className="text-gray-300 list-decimal pl-4">{result.most_popular.b.slice(0, 5).map(w => <li key={w.name}>{w.name}</li>)}</ol>}
        />
      </Section>

      <Section title="Active feuds">
        <SideBySide
          labels={labels}
          a={result.feuds.a.length
            ? <ul className="text-gray-300">{result.feuds.a.slice(0, 5).map(f => <li key={f.name} className="truncate">{f.wrestlers.join(' vs ') || f.name}</li>)}</ul>
            : <p className="text-gray-500">None</p>}
          b={result.feuds.b.length
            ? <ul className="text-gray-300">{result.feuds.b.slice(0, 5).map(f => <li key={f.name} className="truncate">{f.wrestlers.join(' vs ') || f.name}</li>)}</ul>
            : <p className="text-gray-500">None</p>}
        />
      </Section>

      {result.records.length > 0 && (
        <Section title="Records that differ since the split" headingId={recordsHeadingId}>
          <DataTable aria-labelledby={recordsHeadingId} className="text-sm">
            <TableHead>
              <tr className="text-xs text-gray-500 text-left">
                <ColHeader className="font-normal">Wrestler</ColHeader>
                <ColHeader className="font-normal text-amber-300 truncate">{labels[0]}</ColHeader>
                <ColHeader className="font-normal text-sky-300 truncate">{labels[1]}</ColHeader>
              </tr>
            </TableHead>
            <TableBody>
              {result.records.map(r => (
                <tr key={r.name} className="text-gray-300">
                  <RowHeader className="truncate pr-2">{r.name}</RowHeader>
                  <TableCell>{record(r.a)}</TableCell>
                  <TableCell>{record(r.b)}</TableCell>
                </tr>
              ))}
            </TableBody>
          </DataTable>
        </Section>
      )}

      <Section title="Federations">
        <ul className="space-y-1.5">
          {result.federations.map(f => (
            <li key={f.name} className="bg-surface border border-gray-800 rounded p-2">
              <div className="text-sm text-gray-200">{f.name}</div>
              <SideBySide
                labels={labels}
                a={<p className="text-xs text-gray-300">{finances(f.a)}</p>}
                b={<p className="text-xs text-gray-300">{finances(f.b)}</p>}
              />
            </li>
          ))}
        </ul>
      </Section>

      {(result.big_moments.only_in_a.length > 0 || result.big_moments.only_in_b.length > 0) && (
        <Section title="Big moments in only one timeline">
          <SideBySide
            labels={labels}
            a={<ul className="text-xs text-gray-300 space-y-1">{result.big_moments.only_in_a.map(m => <li key={m.date + m.description}>{m.date}: {m.description}</li>)}</ul>}
            b={<ul className="text-xs text-gray-300 space-y-1">{result.big_moments.only_in_b.map(m => <li key={m.date + m.description}>{m.date}: {m.description}</li>)}</ul>}
          />
        </Section>
      )}

      <div className="space-y-1">
        <button
          type="button"
          onClick={copyRecap}
          className="px-3 py-1.5 border border-gray-700 hover:border-amber-600 text-gray-200 text-sm rounded transition"
        >
          Copy how the timelines split
        </button>
        {copied === 'done' && <p role="status" className="text-xs text-green-400">Copied.</p>}
        {copied === 'failed' && (
          <p role="status" className="text-xs text-red-400">
            Copying didn't work here. You can select the text below instead.
          </p>
        )}
        {copied === 'failed' && (
          <pre className="whitespace-pre-wrap text-xs text-gray-300 bg-surface border border-gray-800 rounded p-2">
            {result.recap}
          </pre>
        )}
      </div>
    </div>
  );
}

export default function TimelineCompareDrawer({ worldId, onClose }: TimelineCompareDrawerProps) {
  const [timelines, setTimelines] = useState<RelatedTimeline[] | null>(null);
  const [otherId, setOtherId] = useState('');
  const [result, setResult] = useState<TimelineComparison | null>(null);
  const [comparing, setComparing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const headingRef = useRef<HTMLHeadingElement>(null);
  const compareController = useRef<AbortController | null>(null);

  useEffect(() => {
    headingRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onClose]);

  useEffect(() => {
    const controller = new AbortController();
    api.listTimelines(worldId, controller.signal)
      .then(list => {
        if (controller.signal.aborted) return;
        setTimelines(list);
        setOtherId(list[0]?.world_id ?? '');
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(`Could not load your other worlds: ${getErrorMessage(err)}`);
      });
    return () => {
      controller.abort();
      compareController.current?.abort();
    };
  }, [worldId]);

  const handleCompare = async () => {
    if (!otherId || comparing) return;
    compareController.current?.abort();
    const controller = new AbortController();
    compareController.current = controller;
    setComparing(true);
    setError(null);
    setResult(null);
    try {
      const res = await api.compareTimelines(worldId, otherId, controller.signal);
      if (!controller.signal.aborted) setResult(res);
    } catch (err) {
      if (!controller.signal.aborted) setError(`Could not compare: ${getErrorMessage(err)}`);
    } finally {
      if (!controller.signal.aborted) setComparing(false);
    }
  };

  const related = timelines?.filter(t => t.related) ?? [];
  const unlinked = timelines?.filter(t => !t.related) ?? [];

  return (
    <div className="fixed inset-0 z-40 flex justify-end">
      <button
        type="button"
        aria-label="Close compare"
        tabIndex={-1}
        onClick={onClose}
        className="absolute inset-0 bg-black/50 cursor-default"
      />
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="timeline-compare-title"
        className="relative w-full max-w-lg h-full overflow-y-auto bg-inset border-l border-gray-800 p-4 space-y-4"
      >
        <div className="flex items-center justify-between">
          <h3
            id="timeline-compare-title"
            ref={headingRef}
            tabIndex={-1}
            className="text-sm font-semibold text-gray-200 focus:outline-none"
          >
            Compare timelines
          </h3>
          <button type="button" onClick={onClose} className="text-xs text-gray-400 hover:text-gray-200">
            Close
          </button>
        </div>

        {timelines === null && !error && <p className="text-xs text-gray-500">Loading your other worlds...</p>}

        {timelines !== null && timelines.length === 0 && (
          <p className="text-sm text-gray-400">
            You have no other worlds to compare with yet. Open a branch from a checkpoint first.
          </p>
        )}

        {timelines !== null && timelines.length > 0 && (
          <div className="flex items-end gap-2">
            <div className="flex-1 min-w-0">
              <label htmlFor="timeline-compare-select" className="block text-xs text-gray-400 mb-1">
                Compare this world with
              </label>
              <select
                id="timeline-compare-select"
                value={otherId}
                onChange={e => { setOtherId(e.target.value); setResult(null); }}
                className="w-full bg-surface border border-gray-700 rounded px-2 py-1.5 text-sm text-gray-200"
              >
                {related.length > 0 && (
                  <optgroup label="Same timeline">
                    {related.map(t => (
                      <option key={t.world_id} value={t.world_id}>
                        {t.name}{t.split_date ? ` (split ${t.split_date})` : ''}
                      </option>
                    ))}
                  </optgroup>
                )}
                {unlinked.length > 0 && (
                  <optgroup label="No recorded link (matched by name)">
                    {unlinked.map(t => (
                      <option key={t.world_id} value={t.world_id}>{t.name}</option>
                    ))}
                  </optgroup>
                )}
              </select>
            </div>
            <button
              type="button"
              onClick={handleCompare}
              disabled={!otherId || comparing}
              className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-800 disabled:text-gray-500 text-white text-sm font-medium rounded transition"
            >
              {comparing ? 'Comparing...' : 'Compare'}
            </button>
          </div>
        )}

        {error && (
          <div role="alert" className="p-2 bg-red-900/20 border border-red-800/50 rounded text-xs text-red-400">
            {error}
          </div>
        )}

        {result && <ComparisonView result={result} />}
      </div>
    </div>
  );
}
