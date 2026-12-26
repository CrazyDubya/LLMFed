import { useEffect, useRef, useState } from 'react';
import { api, type MentorshipOverview } from '../api/client';
import { getErrorMessage } from '../utils/errors';

interface MentorshipPanelProps {
  federationId: string;
  dayKey?: string | null;
}

/** Veterans teaching rookies: current pairings, and a way to start one. */
export default function MentorshipPanel({ federationId, dayKey }: MentorshipPanelProps) {
  const [view, setView] = useState<MentorshipOverview | null>(null);
  const [mentorId, setMentorId] = useState('');
  const [protegeId, setProtegeId] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const inFlight = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    api.getMentorships(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.pairs)) setView(data); })
      .catch(() => { /* the roster works without this */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  async function act(move: () => Promise<MentorshipOverview>) {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(true);
    setError('');
    try {
      setView(await move());
      setMentorId('');
      setProtegeId('');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

  if (!view || (view.pairs.length === 0 && (view.mentors.length === 0 || view.rookies.length === 0))) return null;
  const levels = view.rookies.find(r => r.id === protegeId)?.levels;
  // The veteran's best skill that this rookie can still learn from them
  const lesson = levels && view.mentors.find(m => m.id === mentorId)?.teaches.find(t => (levels[t.skill] ?? 50) < t.cap);
  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="mentorship-heading">
      <h3 id="mentorship-heading" className="text-sm font-semibold text-amber-300">Mentorships</h3>
      <p className="text-xs text-gray-400">
        A veteran teaches a rookie what they do best: one point a week, up to five below their own (never above {view.cap}).
      </p>
      {view.pairs.length > 0 && (
        <ul className="text-sm space-y-1">
          {view.pairs.map(p => (
            <li key={p.id} className="flex items-center justify-between gap-2" data-testid="mentorship-row">
              <span className="text-gray-100">
                {p.mentor} teaching {p.protege}
                <span className="text-xs text-gray-400"> · {p.skill_name} {p.level} of {p.cap}</span>
              </span>
              <button type="button" disabled={busy} className="text-xs text-red-300 underline"
                onClick={() => void act(() => api.endMentorship(federationId, p.id))}>
                End
              </button>
            </li>
          ))}
        </ul>
      )}
      {view.mentors.length > 0 && view.rookies.length > 0 && (
        <div className="flex flex-wrap items-end gap-2 text-sm">
          <label className="space-y-1 text-gray-300">
            <span className="block text-xs">Veteran</span>
            <select value={mentorId} disabled={busy} onChange={e => setMentorId(e.target.value)}
              className="rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100">
              <option value="">Choose…</option>
              {view.mentors.map(m => <option key={m.id} value={m.id}>{m.name} ({m.teaches[0].name} {m.teaches[0].level})</option>)}
            </select>
          </label>
          <label className="space-y-1 text-gray-300">
            <span className="block text-xs">Rookie</span>
            <select value={protegeId} disabled={busy} onChange={e => setProtegeId(e.target.value)}
              className="rounded border border-gray-700 bg-gray-900 px-2 py-1 text-gray-100">
              <option value="">Choose…</option>
              {view.rookies.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
          </label>
          <button type="button" disabled={busy || !lesson}
            className="rounded bg-amber-600 px-3 py-1 text-white disabled:bg-gray-700"
            onClick={() => void act(() => api.startMentorship(federationId, mentorId, protegeId))}>
            Start mentorship
          </button>
        </div>
      )}
      {levels && mentorId && (
        <p className="text-xs text-gray-400">
          {lesson ? `They would work on ${lesson.name}, from ${levels[lesson.skill] ?? 50} up to ${lesson.cap}.`
            : 'This rookie has nothing left to learn from them.'}
        </p>
      )}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
