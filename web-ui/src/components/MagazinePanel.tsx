import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type MagazineIssue } from '../api/client';
import { PictureCard } from './MomentCards';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const monthName = (month: string) => new Date(`${month}-15T12:00:00Z`).toLocaleDateString('en-US', { month: 'long', year: 'numeric', timeZone: 'UTC' });

function moved(last: number | null, rank: number) {
  if (last === null) return 'new';
  if (last === rank) return 'same';
  return last > rank ? `up ${last - rank}` : `down ${rank - last}`;
}

function pages(issue: MagazineIssue) {
  const { cover, top, interview, letters, month_in_numbers: n } = issue;
  return [
    { name: 'Cover', body: (
      <div className="mx-auto max-w-64">
        <PictureCard moment={{ key: 'cover', kind: 'title', badge: issue.title, headline: cover.headline, line: cover.line, stars: cover.stars }}
          show={`Issue ${issue.number}`} federation={null} date={monthName(issue.month)} />
      </div>) },
    { name: 'The top ten', body: (
      <ol className="space-y-1">
        {top.map(r => (
          <li key={r.wrestler_id} className="flex gap-2">
            <span className="w-6 text-right text-gray-500">{r.rank}</span>
            <span className="flex-1"><Link to={`/wrestlers/${r.wrestler_id}`} className="text-gray-200 hover:underline">{r.name}</Link>
              <span className="block text-xs text-gray-400">{r.federation ?? 'Free agent'}, {r.wins}-{r.losses}{r.draws ? `-${r.draws}` : ''}</span></span>
            <span className="text-xs text-gray-400">{moved(r.last, r.rank)}</span>
          </li>
        ))}
      </ol>) },
    ...(interview ? [{ name: 'The interview', body: (
      <div className="space-y-3">
        <p className="font-medium text-gray-200">Five minutes with {interview.name}</p>
        {interview.asked.map((x, i) => <div key={i}><p className="text-gray-400">{x.q}</p><p className="text-gray-200">“{x.a}”</p></div>)}
      </div>) }] : []),
    { name: 'Letters', body: (
      <div className="space-y-3">
        {letters.map((l, i) => <blockquote key={i}><p className="text-gray-200">{l.text}</p><footer className="text-xs text-gray-400">{l.from}</footer></blockquote>)}
        <p className="border-t border-gray-800 pt-2 text-xs text-gray-400">
          The month in numbers: {n.shows} {n.shows === 1 ? 'show' : 'shows'}, {n.title_changes} new {n.title_changes === 1 ? 'champion' : 'champions'}, {n.signings} {n.signings === 1 ? 'signing' : 'signings'}.
        </p>
      </div>) },
  ];
}

/** The monthly magazine: turn the pages, or take an older issue off the shelf. */
export default function MagazinePanel({ worldId, dayKey }: { worldId: string; dayKey?: string | null }) {
  const [months, setMonths] = useState<string[]>([]);
  const [issue, setIssue] = useState<MagazineIssue | null>(null);
  const [wanted, setWanted] = useState<string | undefined>();
  const [page, setPage] = useState(0);
  const newest = dayKey?.slice(0, 7);
  useEffect(() => {
    const controller = new AbortController();
    api.getMagazine(worldId, wanted, controller.signal)
      .then(data => {
        if (controller.signal.aborted || !data || !Array.isArray(data.months)) return;
        setMonths(data.months);
        setIssue(data.issue);
        setPage(0);
      })
      .catch(() => { /* no magazine to show */ });
    return () => controller.abort();
  }, [worldId, wanted, newest]);

  if (!issue) return null;
  const all = pages(issue);
  const at = Math.min(page, all.length - 1);
  return (
    <section aria-labelledby="magazine" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 id="magazine" className="font-medium text-white">{issue.title}, {monthName(issue.month)}</h3>
        {months.length > 1 && (
          <select value={issue.month} onChange={e => setWanted(e.target.value)} aria-label="Pick an issue"
            className="rounded border border-gray-700 bg-surface px-2 py-1 text-xs text-gray-200">
            {months.map(m => <option key={m} value={m}>{monthName(m)}</option>)}
          </select>
        )}
      </div>
      <div aria-live="polite">
        <h4 className="mb-2 text-xs uppercase tracking-wide text-gray-400">{all[at].name}</h4>
        {all[at].body}
      </div>
      <div className="flex items-center justify-between">
        <button type="button" className={button} disabled={at === 0} onClick={() => setPage(at - 1)}>Previous page</button>
        <span className="text-xs text-gray-500">{at + 1} of {all.length}</span>
        <button type="button" className={button} disabled={at === all.length - 1} onClick={() => setPage(at + 1)}>Next page</button>
      </div>
    </section>
  );
}
