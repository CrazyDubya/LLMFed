import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type PressConference, type PressView } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { isPressView, scoopNote } from '../utils/press';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

interface PressPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the press is read again. */
  dayKey?: string | null;
}

const button = 'px-2 py-0.5 rounded border border-gray-700 text-[11px] text-gray-200 hover:border-amber-500 disabled:opacity-40';

const MOOD_COLOUR: Record<string, string> = {
  friendly: 'text-green-400', neutral: 'text-gray-400', cool: 'text-amber-400', hostile: 'text-red-400',
};

/** The writers who cover your promotion, the press conference after a big show, their scoops, and leaks. */
export default function PressPanel({ worldId, dayKey }: PressPanelProps) {
  const queryClient = useQueryClient();
  const [picks, setPicks] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const queryKey = ['press', worldId, dayKey ?? null] as const;
  const { data: view = null } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getPress(worldId, signal);
      return isPressView(data) ? data : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  if (!view) return null;

  const act = async (fn: () => Promise<PressView>) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const data = await fn();
      if (isPressView(data)) queryClient.setQueryData<PressView | null>(queryKey, data);
      setPicks({});
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const open = view.conferences.find(c => c.status === 'open');
  const last = view.conferences.find(c => c.status !== 'open');

  const answered = (c: PressConference) => (
    <div className="space-y-1">
      <p className="text-xs text-gray-400">
        {c.status === 'expired' ? `You skipped the press after ${c.show_name ?? 'the show'}.`
          : `After ${c.show_name ?? 'the show'}:`}
      </p>
      <ul className="text-xs text-gray-300 list-disc pl-4">
        {c.effects.map((line, i) => <li key={i}>{line}</li>)}
      </ul>
    </div>
  );

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="press-heading">
      <div>
        <SectionHeading as="h2" variant="panel" id="press-heading" className="text-sm font-semibold text-amber-300">The press</SectionHeading>
        <p className="text-xs text-gray-500">
          Four writers cover the business. Some care more about being right than others.
        </p>
      </div>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {open && (
        <div className="space-y-2 border border-amber-700/50 rounded p-2">
          <p className="text-xs text-amber-200">
            Press conference after {open.show_name ?? 'the show'}. Answer by {open.expires_date}, or it counts as a no-show.
          </p>
          {open.questions.map(q => (
            <fieldset key={q.id} className="space-y-1">
              <legend className="text-xs text-gray-200">
                <span className="text-gray-400">{q.reporter}{q.outlet ? ` (${q.outlet})` : ''}: </span>{q.text}
              </legend>
              <div className="flex flex-wrap gap-2">
                {q.choices.map(choice => (
                  <label key={choice.key} className="flex items-center gap-1 text-[11px] text-gray-300">
                    <input type="radio" name={`press-${q.id}`} value={choice.key} disabled={busy}
                      checked={(picks[q.id] ?? 'no_comment') === choice.key}
                      onChange={() => setPicks(p => ({ ...p, [q.id]: choice.key }))} />
                    {choice.label}
                  </label>
                ))}
              </div>
            </fieldset>
          ))}
          <button type="button" className={button} disabled={busy}
            onClick={() => act(() => api.answerPress(worldId, open.id, picks))}>Give your answers</button>
        </div>
      )}
      {!open && last && answered(last)}

      <ul className="space-y-1" aria-label="Writers">
        {view.reporters.map(r => (
          <li key={r.id} className="flex items-center justify-between gap-2 text-xs">
            <span className="text-gray-200">
              {r.name} <span className="text-gray-500">· {r.outlet} · credibility {r.credibility}</span>
              <span className={MOOD_COLOUR[r.mood] ?? 'text-gray-400'}> · {r.mood}</span>
            </span>
            {r.takes_leaks && view.leak.available && (
              <button type="button" className={button} disabled={busy}
                onClick={() => act(() => api.leakToPress(worldId, r.id))}>Leak a story</button>
            )}
          </li>
        ))}
      </ul>
      {!view.leak.available && view.leak.next_date && (
        <p className="text-[11px] text-gray-500">Your next leak can go out on {view.leak.next_date}.</p>
      )}

      {view.scoops.length > 0 && (
        <div className="space-y-1">
          <SectionHeading as="h3" variant="panel" className="text-xs font-semibold text-gray-300">What they're saying about you</SectionHeading>
          <ul className="space-y-1">
            {view.scoops.map(s => (
              <li key={s.id} className="text-xs text-gray-300">
                {s.claim}
                <span className="text-gray-500"> · {s.outlet} · {scoopNote(s.status, s.stance)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}
