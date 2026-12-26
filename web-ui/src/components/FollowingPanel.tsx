import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type Followable, type Follows } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { SectionHeading } from './ui';

interface FollowingPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the list refreshes. */
  dayKey?: string | null;
}

/** Who and what you follow in this world: wrestlers, promotions and titles, and where each one stands. */
export default function FollowingPanel({ worldId, dayKey }: FollowingPanelProps) {
  const [view, setView] = useState<Follows | null>(null);
  const [pick, setPick] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getFollows(worldId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.following)) setView(data); })
      .catch(() => { /* the list is a nicety; a failed read shows nothing */ });
    return () => controller.abort();
  }, [worldId, dayKey]);

  if (!view) return null;
  const subjects = view.subjects;
  const key = (s: Followable) => `${s.kind}:${s.id}`;
  const chosen = subjects?.options.find(o => key(o) === pick);

  const setSubject = async (subject: Followable, following: boolean) => {
    setBusy(true);
    setError('');
    try {
      const next = await api.setSubjectFollow(worldId, subject, following);
      setView(v => v && { ...v, subjects: next });
      setPick('');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="following-heading">
      <SectionHeading id="following-heading" className="text-sm font-semibold text-amber-300">
        Following <span className="text-gray-400 font-normal">({view.following.length} of {view.limit})</span>
      </SectionHeading>
      {view.following.length === 0 ? (
        <p className="text-xs text-gray-500">Follow anyone from their wrestler page to hear when they move, win or lose a title, get hurt or retire.</p>
      ) : (
        <ul className="divide-y divide-gray-800 text-sm">
          {view.following.map(f => {
            const status = [
              f.active ? (f.promotion ?? 'free agent') : 'retired',
              ...f.titles,
              f.injured ? 'injured' : null,
              f.contract_ends ? `contract to ${f.contract_ends}` : null,
            ].filter(Boolean).join(' · ');
            const last = f.last_match;
            return (
              <li key={f.wrestler_id} className="py-2" data-testid="followed-wrestler">
                <Link to={`/wrestlers/${f.wrestler_id}`} className="text-gray-100 hover:text-amber-300">{f.name}</Link>
                <span className="ml-2 text-xs text-gray-500">{status}</span>
                {last && (
                  <p className="text-xs text-gray-400">
                    Last: {last.result} at <Link to={`/show/${last.show_id}/page`} className="underline">{last.show}</Link>, {last.date}
                    {last.rating != null && ` (${last.rating.toFixed(2)}★)`}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
      )}
      {subjects && (
        <div className="border-t border-gray-800 pt-2 space-y-2">
          {subjects.following.length > 0 && (
            <ul className="space-y-1 text-sm" aria-label="Promotions and titles you follow">
              {subjects.following.map(s => (
                <li key={key(s)} className="flex items-baseline justify-between gap-2" data-testid="followed-subject">
                  <span className="text-gray-100">{s.name} <span className="text-xs text-gray-500">{s.about}</span></span>
                  <button type="button" disabled={busy} aria-label={`Unfollow ${s.name}`}
                    className="text-xs text-gray-400 underline hover:text-gray-200" onClick={() => void setSubject(s, false)}>
                    Unfollow
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <label htmlFor="follow-subject" className="text-gray-400">Follow a promotion or a title</label>
            <select id="follow-subject" value={pick} disabled={busy} onChange={e => setPick(e.target.value)}
              className="rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100">
              <option value="">Choose…</option>
              {(['promotion', 'title'] as const).map(kind => (
                <optgroup key={kind} label={kind === 'promotion' ? 'Promotions' : 'Titles'}>
                  {subjects.options.filter(o => o.kind === kind).map(o => <option key={key(o)} value={key(o)}>{o.name}</option>)}
                </optgroup>
              ))}
            </select>
            <button type="button" disabled={busy || !chosen} onClick={() => chosen && void setSubject(chosen, true)}
              className="rounded border border-gray-700 px-2 py-1 text-gray-200 hover:border-amber-500 disabled:opacity-40">
              Follow
            </button>
          </div>
          {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
        </div>
      )}
    </section>
  );
}
