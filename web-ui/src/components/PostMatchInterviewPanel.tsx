import { useCallback, useEffect, useState } from 'react';
import { api, type InterviewCall, type InterviewMatch, type InterviewView } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { SectionHeading } from './ui';

interface PostMatchInterviewPanelProps {
  showId: string;
}

const MIN_CHARS = 20;
const MAX_CHARS = 1200;
const button = 'px-2 py-1 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';

const CALL_LABELS: Record<InterviewCall, string> = {
  none: 'Just talk',
  call_out: 'Call someone out',
  title_shot: 'Demand a title shot',
  turn_face: 'Turn face',
  turn_heel: 'Turn heel',
};

function isView(data: unknown): data is InterviewView {
  return !!data && typeof data === 'object' && Array.isArray((data as InterviewView).matches);
}

function callLine(call: InterviewCall, target: string | null, title: string | null): string {
  if (call === 'call_out' && target) return `Called out ${target}`;
  if (call === 'title_shot') return title ? `Demanded a shot at the ${title}` : 'Demanded a title shot';
  if (call === 'turn_face') return 'Turned face';
  if (call === 'turn_heel') return 'Turned heel';
  return '';
}

function sentence(text: string): string {
  return /[.!?]$/.test(text) ? text : `${text}.`;
}

interface FormProps {
  showId: string;
  match: InterviewMatch;
  targets: Record<string, { id: string; name: string }[]>;
  onDone: (view: InterviewView) => void;
}

function InterviewForm({ showId, match, targets, onDone }: FormProps) {
  const [speaker, setSpeaker] = useState(match.winner_id ?? match.speakers[0]?.id ?? '');
  const [call, setCall] = useState<InterviewCall>('none');
  const [target, setTarget] = useState('');
  const [content, setContent] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const options = targets[speaker] ?? [];
  const request = { match_id: match.match_id, wrestler_id: speaker, call,
    target_wrestler_id: call === 'call_out' ? target || null : null };
  const ready = !!speaker && content.trim().length >= MIN_CHARS && (call !== 'call_out' || !!target);

  const draft = async () => {
    setBusy(true);
    setError('');
    try {
      const result = await api.draftInterview(showId, request);
      setContent(result.content);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const cut = async () => {
    setBusy(true);
    setError('');
    try {
      const result = await api.cutInterview(showId, { ...request, content: content.trim() });
      if (isView(result)) onDone(result);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap gap-2 text-xs">
        <label className="flex items-center gap-1 text-gray-400">
          Who speaks
          <select aria-label="Who speaks" value={speaker} onChange={e => setSpeaker(e.target.value)}
            className="bg-gray-900 border border-gray-700 rounded px-1 py-0.5 text-gray-200">
            {match.speakers.map(s => (
              <option key={s.id} value={s.id}>{s.name} ({s.result})</option>
            ))}
          </select>
        </label>
        <label className="flex items-center gap-1 text-gray-400">
          What they want
          <select aria-label="What they want" value={call} onChange={e => setCall(e.target.value as InterviewCall)}
            className="bg-gray-900 border border-gray-700 rounded px-1 py-0.5 text-gray-200">
            {(Object.keys(CALL_LABELS) as InterviewCall[]).map(c => (
              <option key={c} value={c}>{CALL_LABELS[c]}</option>
            ))}
          </select>
        </label>
        {call === 'call_out' && (
          <label className="flex items-center gap-1 text-gray-400">
            Who
            <select aria-label="Who to call out" value={target} onChange={e => setTarget(e.target.value)}
              className="bg-gray-900 border border-gray-700 rounded px-1 py-0.5 text-gray-200">
              <option value="">Pick someone</option>
              {options.map(o => <option key={o.id} value={o.id}>{o.name}</option>)}
            </select>
          </label>
        )}
      </div>
      <textarea aria-label="Interview words" value={content} maxLength={MAX_CHARS} rows={3}
        onChange={e => setContent(e.target.value)}
        placeholder="What do they say into the microphone?"
        className="w-full bg-gray-900 border border-gray-700 rounded p-2 text-sm text-gray-100" />
      <div className="flex flex-wrap items-center gap-2">
        <button type="button" className={button} disabled={busy || !speaker} onClick={draft}>Write it for me</button>
        <button type="button" className={button} disabled={busy || !ready} onClick={cut}>Cut the interview</button>
        <span className="text-xs text-gray-500">{content.trim().length}/{MAX_CHARS}</span>
      </div>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </div>
  );
}

/** Interviews after each match on the promoter's own show: write one (or start from a draft), see how it landed. */
export default function PostMatchInterviewPanel({ showId }: PostMatchInterviewPanelProps) {
  const [view, setView] = useState<InterviewView | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [error, setError] = useState('');

  const load = useCallback((signal?: AbortSignal) => {
    api.getInterviews(showId, signal)
      .then(data => { if (!signal?.aborted && isView(data)) setView(data); })
      .catch(e => { if (!signal?.aborted) setError(getErrorMessage(e)); });
  }, [showId]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  if (!view) return error ? <p role="alert" className="text-xs text-red-400">{error}</p> : null;
  if (view.matches.length === 0) return null;
  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="interviews-heading">
      <div>
        <SectionHeading as="h2" variant="panel" id="interviews-heading" className="text-sm font-semibold text-amber-300">Post-match interviews</SectionHeading>
        <p className="text-xs text-gray-500">
          One speaker per match, up to {view.window_days} days after the show. Call-outs and title demands go to the
          Locker Room.
        </p>
      </div>
      {view.matches.map(m => (
        <div key={m.match_id} className="border-t border-gray-800 pt-2 space-y-1">
          <div className="flex items-center justify-between gap-2">
            <span className="text-sm text-gray-200">{m.label}</span>
            {m.can_interview && open !== m.match_id && (
              <button type="button" className={button} onClick={() => setOpen(m.match_id)}>Interview</button>
            )}
          </div>
          {m.interview ? (
            <div className="text-xs space-y-1">
              <p className="text-gray-300">
                <span className="font-semibold">{m.interview.wrestler_name}:</span> “{m.interview.content}”
              </p>
              <p className="text-gray-500">
                {m.interview.quality != null && <>Landed at {m.interview.quality.toFixed(1)} of 5. </>}
                {m.interview.verdict_reason}
                {m.interview.written_by !== 'player' && ' Written by AI.'}
              </p>
              {callLine(m.interview.call, m.interview.target_name, m.interview.championship_name) && (
                <p className="text-amber-200">
                  {callLine(m.interview.call, m.interview.target_name, m.interview.championship_name)}.
                  {m.interview.outcome && ` ${sentence(m.interview.outcome)}`}
                </p>
              )}
            </div>
          ) : open === m.match_id && m.can_interview ? (
            <InterviewForm showId={showId} match={m} targets={view.call_targets}
              onDone={next => { setView(next); setOpen(null); }} />
          ) : !m.can_interview ? (
            <p className="text-xs text-gray-500">Interviews for this match are closed.</p>
          ) : null}
        </div>
      ))}
    </section>
  );
}
