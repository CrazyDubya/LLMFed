import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type Rival, type RivalsView } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { APPROACH_LABELS, RESPONSE_LABELS, invasionLine, isRivalsView } from '../utils/rivals';
import ProvenanceBadge from './ProvenanceBadge';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

interface RivalsPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the rivals are read again. */
  dayKey?: string | null;
}

const button = 'px-2 py-0.5 rounded border border-gray-700 text-[11px] text-gray-200 hover:border-amber-500 disabled:opacity-40';
const field = 'w-full rounded border border-gray-700 bg-gray-900 px-2 py-1 text-xs text-gray-200';

const MOOD_COLOUR: Record<string, string> = {
  Friendly: 'text-green-400', Warm: 'text-green-300', Neutral: 'text-gray-400', Cold: 'text-amber-400',
  Hostile: 'text-red-400',
};

/** The people who run the AI promotions: what they think of you, talks with them, and invasions. */
export default function RivalsPanel({ worldId, dayKey }: RivalsPanelProps) {
  const queryClient = useQueryClient();
  const [openId, setOpenId] = useState<string | null>(null);
  const [approach, setApproach] = useState('respect');
  const [words, setWords] = useState('');
  const [showId, setShowId] = useState('');
  const [team, setTeam] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const queryKey = ['rivals', worldId, dayKey ?? null] as const;
  const { data: view = null } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getRivals(worldId, signal);
      return isRivalsView(data) ? data : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  if (!view || view.rivals.length === 0) return null;

  const act = async (fn: () => Promise<RivalsView>, after?: () => void) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const data = await fn();
      if (isRivalsView(data)) queryClient.setQueryData<RivalsView | null>(queryKey, data);
      after?.();
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const nameOf = (id: string) => view.rivals.find(r => r.federation_id === id)?.promoter.name ?? 'A rival';
  const calls = view.calls ?? [];
  const ringing = calls.filter(c => c.status === 'ringing');
  const lastCall = calls.find(c => c.status !== 'ringing');
  const pending = view.invasions.filter(i => i.status === 'planned');
  const planningOut = pending.some(i => i.direction === 'out');
  const toggle = (id: string) => setTeam(t => t.includes(id) ? t.filter(x => x !== id)
    : t.length < view.max_invaders ? [...t, id] : t);

  const detail = (r: Rival) => {
    const lastTalk = view.talks.find(t => t.rival_federation_id === r.federation_id);
    return (
      <div className="space-y-2 border-l border-gray-800 pl-3">
        <p className="text-xs text-gray-400">
          &ldquo;{r.promoter.catchphrase}&rdquo; Respects {r.promoter.respects}; despises {r.promoter.despises}.
        </p>
        {r.booker_style && (
          <p className="text-xs text-gray-400" data-testid="rival-booker-style">
            <span className="text-gray-500">Books like: </span>{r.booker_style.label}. {r.booker_style.description}
          </p>
        )}
        {r.grudges.length > 0 && (
          <ul className="text-[11px] text-gray-400 list-disc pl-4" aria-label={`Grudges ${r.promoter.name} holds`}>
            {r.grudges.slice(0, 3).map((g, i) => <li key={i}>{g.reason} ({g.date})</li>)}
          </ul>
        )}
        {lastTalk && (
          <div className="flex items-start justify-between gap-2">
            <p className="text-xs text-gray-300">
              <span className="text-gray-500">{lastTalk.outcome_label}: </span>{lastTalk.reply}
            </p>
            <ProvenanceBadge byAi={lastTalk.voiced_by_ai} />
          </div>
        )}

        {r.next_talk_date ? (
          <p className="text-[11px] text-gray-500">{r.promoter.name} takes your next call on {r.next_talk_date}.</p>
        ) : (
          <div className="space-y-1">
            <label className="block text-[11px] text-gray-400">
              Approach
              <select className={field} value={approach} disabled={busy} onChange={e => setApproach(e.target.value)}>
                {view.approaches.map(a => <option key={a} value={a}>{APPROACH_LABELS[a] ?? a}</option>)}
              </select>
            </label>
            <label className="block text-[11px] text-gray-400">
              Your words (optional)
              <textarea className={field} rows={2} value={words} disabled={busy} onChange={e => setWords(e.target.value)} />
            </label>
            <button type="button" className={button} disabled={busy}
              onClick={() => act(() => api.talkToRival(worldId, r.federation_id, approach, words),
                () => setWords(''))}>Talk to {r.promoter.name}</button>
          </div>
        )}

        {r.truce_until ? (
          <p className="text-[11px] text-gray-500">Truce until {r.truce_until}: no invasions either way.</p>
        ) : !planningOut && r.shows.length > 0 && (
          <div className="space-y-1">
            <label className="block text-[11px] text-gray-400">
              Crash one of their shows
              <select className={field} value={showId} disabled={busy} onChange={e => setShowId(e.target.value)}>
                <option value="">Pick a show</option>
                {r.shows.map(s => <option key={s.id} value={s.id}>{s.name} · {s.game_date}</option>)}
              </select>
            </label>
            <fieldset className="flex flex-wrap gap-2">
              <legend className="text-[11px] text-gray-400">Send up to {view.max_invaders}</legend>
              {view.roster.map(w => (
                <label key={w.id} className="flex items-center gap-1 text-[11px] text-gray-300">
                  <input type="checkbox" checked={team.includes(w.id)} disabled={busy}
                    onChange={() => toggle(w.id)} />
                  {w.name}
                </label>
              ))}
            </fieldset>
            <button type="button" className={button} disabled={busy || !showId || team.length === 0}
              onClick={() => act(() => api.planInvasion(worldId, showId, team), () => { setShowId(''); setTeam([]); })}>
              Plan the invasion
            </button>
          </div>
        )}
      </div>
    );
  };

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="rivals-heading">
      <div>
        <SectionHeading as="h2" variant="panel" id="rivals-heading" className="text-sm font-semibold text-amber-300">Rival promoters</SectionHeading>
        <p className="text-xs text-gray-500">
          The people who run the other promotions. They remember what you say and do.
        </p>
      </div>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {ringing.map(c => (
        <div key={c.id} className="text-xs text-gray-200 border border-amber-700/50 rounded p-2 space-y-1" data-testid="rival-call">
          <p><span className="text-amber-300">{nameOf(c.rival_federation_id)} is on the phone: </span>&ldquo;{c.line}&rdquo;</p>
          <div className="flex flex-wrap gap-2" role="group" aria-label={`Answer ${nameOf(c.rival_federation_id)}`}>
            {c.choices.map(o => (
              <button key={o.key} type="button" className={button} disabled={busy}
                onClick={() => act(() => api.answerRivalCall(worldId, c.id, o.key))}>{o.label}</button>
            ))}
            <span className="text-[11px] text-gray-500 self-center">Rings until {c.answer_by}</span>
          </div>
        </div>
      ))}
      {lastCall?.outcome && (
        <p className="text-xs text-gray-400">
          <span className="text-gray-500">{nameOf(lastCall.rival_federation_id)}&apos;s call: </span>{lastCall.outcome}
        </p>
      )}

      {pending.length > 0 && (
        <ul className="space-y-2" aria-label="Invasions coming up">
          {pending.map(inv => (
            <li key={inv.id} className="text-xs text-gray-200 border border-amber-700/50 rounded p-2 space-y-1">
              <p>{invasionLine(inv)}</p>
              {inv.direction === 'out' ? (
                <button type="button" className={button} disabled={busy}
                  onClick={() => act(() => api.callOffInvasion(worldId, inv.id))}>Call it off</button>
              ) : (
                <div className="flex flex-wrap gap-2" role="group" aria-label="Your answer">
                  {view.responses.map(r => (
                    <button key={r} type="button" disabled={busy} aria-pressed={inv.response === r}
                      className={`${button} ${inv.response === r ? 'border-amber-500' : ''}`}
                      onClick={() => act(() => api.answerInvasion(worldId, inv.id, r))}>
                      {RESPONSE_LABELS[r] ?? r}
                    </button>
                  ))}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}

      <ul className="space-y-2" aria-label="Rivals">
        {view.rivals.map(r => (
          <li key={r.federation_id} className="space-y-2">
            <button type="button" className="w-full flex items-center justify-between gap-2 text-left text-xs"
              aria-expanded={openId === r.federation_id}
              onClick={() => { setOpenId(openId === r.federation_id ? null : r.federation_id); setError(''); }}>
              <span className="text-gray-200">
                {r.promoter.name} <span className="text-gray-500">· {r.short_name} · {r.promoter.style_label}</span>
              </span>
              <span className={MOOD_COLOUR[r.mood] ?? 'text-gray-400'}>{r.mood}</span>
            </button>
            {openId === r.federation_id && detail(r)}
          </li>
        ))}
      </ul>

      {view.invasions.some(i => i.status !== 'planned') && (
        <div className="space-y-1">
          <SectionHeading as="h3" variant="panel" className="text-xs font-semibold text-gray-300">Past invasions</SectionHeading>
          <ul className="text-xs text-gray-400 space-y-1">
            {view.invasions.filter(i => i.status !== 'planned').map(i => <li key={i.id}>{invasionLine(i)}</li>)}
          </ul>
        </div>
      )}
    </section>
  );
}
