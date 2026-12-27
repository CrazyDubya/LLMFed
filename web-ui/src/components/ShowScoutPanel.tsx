import { useEffect, useState } from 'react';
import { api, type ShowScouts } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const select = 'rounded border border-gray-700 bg-surface px-2 py-1.5 text-sm text-gray-200 min-w-0 max-w-full';

/** Put one of your people in the crowd at a rival's show and read what they saw. */
export default function ShowScoutPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [view, setView] = useState<ShowScouts | null>(null);
  const [show, setShow] = useState('');
  const [who, setWho] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getShowScouts(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.shows)) setView(data); })
      .catch(() => { /* the rest of the page still works */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view || (!view.out && view.shows.length === 0 && view.reports.length === 0)) return null;
  const person = view.people.find(p => p.wrestler_id === who);

  const send = async () => {
    setBusy(true);
    setError('');
    try {
      setView(await api.sendShowScout(federationId, show, who));
      setShow('');
      setWho('');
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="show-scouts" className="rounded-lg border border-gray-800 bg-panel p-4 space-y-3 text-sm text-gray-300">
      <h3 id="show-scouts" className="font-medium text-white">Scout a rival's show</h3>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
      {view.out ? (
        <p>{view.out.who} will be in the crowd at {view.out.rival}'s {view.out.show} on {view.out.date}.</p>
      ) : view.shows.length > 0 && (
        <form className="flex flex-wrap items-center gap-2" onSubmit={e => { e.preventDefault(); void send(); }}>
          <select aria-label="Show to scout" value={show} onChange={e => setShow(e.target.value)} className={select}>
            <option value="">Which show</option>
            {view.shows.map(s => <option key={s.show_id} value={s.show_id}>{s.promotion}: {s.name}, {s.date}</option>)}
          </select>
          <select aria-label="Who to send" value={who} onChange={e => setWho(e.target.value)} className={select}>
            <option value="">Who goes</option>
            {view.people.map(p => <option key={p.wrestler_id} value={p.wrestler_id}>{p.name}</option>)}
          </select>
          <button type="submit" disabled={busy || !show || !who}
            className="rounded bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:bg-gray-700">
            Send for ${view.cost.toLocaleString()}
          </button>
          <p className="basis-full text-xs text-gray-500">
            {person ? `${person.name} picks up about ${person.hears}% of what's going on, with a ${person.spotted}% chance of being recognised.`
              : 'Sharp ring minds notice more. Famous faces get recognised.'}
          </p>
        </form>
      )}
      {view.reports.map((r, i) => (
        <details key={`${r.show_id}-${r.date}`} open={i === 0}>
          <summary className="cursor-pointer text-gray-200">{r.who} at {r.rival}'s {r.show}, {r.date}</summary>
          {r.lines && r.lines.length > 0
            ? <ul className="mt-1 list-disc space-y-1 pl-5 text-xs text-gray-400">{r.lines.map(l => <li key={l}>{l}</li>)}</ul>
            : <p className="mt-1 text-xs text-gray-500">{r.status === 'nothing' ? 'The show never ran.' : 'Nothing worth repeating.'}</p>}
        </details>
      ))}
    </section>
  );
}
