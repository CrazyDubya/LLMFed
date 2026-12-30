import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type BookerAsk, type BookerTalkView } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import ProvenanceBadge from './ProvenanceBadge';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

interface BookerTalkPanelProps {
  worldId: string;
  wrestlerId: string;
  /** Changes when the day moves on, so the talks are read again. */
  dayKey?: string | null;
}

const box = 'rounded bg-surface p-3 space-y-2';
const button = 'px-2 py-1 rounded text-xs border border-gray-700 text-gray-200 hover:border-gray-500 disabled:opacity-50';
const field = 'w-full rounded bg-panel border border-gray-700 px-2 py-1 text-xs text-gray-200';

const ASK_TITLES: Record<BookerAsk, string> = {
  match: 'A match on the next show',
  challenge: 'A match with someone',
  title_shot: 'A title shot',
  feud: 'A feud with someone',
  alliance: 'Team up with someone',
};
const NEEDS_TARGET: BookerAsk[] = ['challenge', 'feud', 'alliance'];

const STATUS_TEXT: Record<string, string> = {
  pending: 'Waiting on your booker',
  granted: 'Yes',
  fulfilled: 'Yes, and it happened',
  denied: 'No',
  expired: 'Dropped',
};

function isView(value: unknown): value is BookerTalkView {
  return !!value && typeof value === 'object' && Array.isArray((value as BookerTalkView).talks);
}

/** A wrestler player asks their booker for something in their own words and reads the answer. */
export default function BookerTalkPanel({ worldId, wrestlerId, dayKey }: BookerTalkPanelProps) {
  const queryClient = useQueryClient();
  const [ask, setAsk] = useState<BookerAsk>('match');
  const [target, setTarget] = useState('');
  const [title, setTitle] = useState('');
  const [words, setWords] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const queryKey = ['booker-talks', worldId, wrestlerId, dayKey ?? null] as const;
  const { data: view = null } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getBookerTalks(worldId, wrestlerId, signal);
      return isView(data) ? data : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  if (!view) return null;

  const needsTarget = NEEDS_TARGET.includes(ask);
  const choices = view.roster.filter(r => ask === 'alliance' || r.can_face);
  const canSend = view.can_talk && !busy && (!needsTarget || !!target) && (ask !== 'title_shot' || view.titles.length > 0);

  async function send() {
    setBusy(true);
    setError('');
    try {
      const next = await api.talkToBooker(worldId, wrestlerId, {
        ask,
        words: words.trim() || undefined,
        target_wrestler_id: needsTarget ? target : undefined,
        championship_id: ask === 'title_shot' && title ? title : undefined,
      });
      if (isView(next)) queryClient.setQueryData<BookerTalkView | null>(queryKey, next);
      setWords('');
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-labelledby="booker-talk" className="mt-6 border-t border-gray-800 pt-5 space-y-3">
      <SectionHeading as="h2" variant="panel" id="booker-talk" className="text-white font-medium">Talk to your booker</SectionHeading>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      <div className={box}>
        {view.can_talk ? (
          <form className="space-y-2" onSubmit={e => { e.preventDefault(); if (canSend) void send(); }}>
            <label className="block text-xs text-gray-400" htmlFor="booker-ask">What do you want?</label>
            <select id="booker-ask" className={field} value={ask}
              onChange={e => { setAsk(e.target.value as BookerAsk); setTarget(''); }}>
              {view.asks.map(a => <option key={a} value={a}>{ASK_TITLES[a]}</option>)}
            </select>
            {needsTarget && (
              <select aria-label="Who" className={field} value={target} onChange={e => setTarget(e.target.value)}>
                <option value="">Pick who</option>
                {choices.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
              </select>
            )}
            {ask === 'title_shot' && (view.titles.length > 0 ? (
              <select aria-label="Which title" className={field} value={title} onChange={e => setTitle(e.target.value)}>
                <option value="">The top title in your division</option>
                {view.titles.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            ) : (
              <p className="text-xs text-gray-500">There's no title here you could challenge for.</p>
            ))}
            <textarea aria-label="Make your case" className={field} maxLength={view.max_chars} rows={3}
              placeholder="Make your case (optional). A strong pitch helps a little."
              value={words} onChange={e => setWords(e.target.value)} />
            <button type="submit" className={button} disabled={!canSend}>Ask the booker</button>
          </form>
        ) : (
          <p className="text-xs text-gray-400">{view.blocked_by}</p>
        )}
      </div>

      {view.talks.length > 0 && (
        <ul className="space-y-2" aria-label="Your talks with the booker">
          {view.talks.map(t => (
            <li key={t.id} className={box}>
              <p className="text-xs text-gray-400">
                {t.talk_date}: you asked for {t.ask_text}. <span className="text-amber-300">{STATUS_TEXT[t.status] ?? t.status}</span>
              </p>
              {t.words && <p className="text-xs text-gray-300">You said: &ldquo;{t.words}&rdquo;</p>}
              {t.reply ? (
                <div className="flex items-start justify-between gap-2">
                  <p className="text-xs text-white">{t.booker ?? 'The booker'}: &ldquo;{t.reply}&rdquo;</p>
                  {!t.booker_is_player && <ProvenanceBadge byAi={t.voiced_by_ai} />}
                </div>
              ) : !t.answered && (
                <p className="text-xs text-gray-500">{t.booker_is_player ? 'Your promoter will answer.' : 'No answer yet.'}</p>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
