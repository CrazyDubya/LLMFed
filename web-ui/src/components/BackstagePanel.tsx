import { useId, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api, type BackstageTalk, type TalkApproach } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import ProvenanceBadge from './ProvenanceBadge';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';
import { Skeleton } from './ui';

export const APPROACH_LABELS: Record<TalkApproach, string> = {
  praise: 'Praise their work',
  listen: 'Hear them out',
  promise_match: 'Promise a match in 2 weeks',
  promise_title_shot: 'Promise a title shot in 30 days',
  discuss_contract: 'Talk about a new contract',
};

const field = 'mt-1 w-full rounded bg-surface border border-gray-700 p-1 text-white';

const PROMISE_LABELS: Record<string, string> = {
  open: 'open',
  kept: 'kept',
  broken: 'broken',
  void: 'no longer applies',
};

function promiseText(talk: BackstageTalk): string {
  const what = talk.promise_kind === 'title_shot' ? `a shot at the ${talk.championship_name ?? 'title'}` : 'a match';
  return `Promised ${what} by ${talk.promise_deadline}: ${PROMISE_LABELS[talk.promise_status ?? 'open']}.`;
}

/**
 * Backstage talks for a promoter: pick a wrestler and an approach, add a few
 * words if you like, and read their answer. The outcome follows the game's
 * rules; the answer is the wrestler's voice. Reloads when `dayKey` changes.
 */
export default function BackstagePanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const [actionError, setActionError] = useState('');
  const [busy, setBusy] = useState(false);
  const [wrestlerId, setWrestlerId] = useState('');
  const [approach, setApproach] = useState<TalkApproach>('praise');
  const [titleId, setTitleId] = useState('');
  const [words, setWords] = useState('');
  const id = useId();

  const query = useQuery({
    queryKey: ['federation-talks', federationId, dayKey ?? null],
    queryFn: async ({ signal }) => {
      const res = await api.getFederationTalks(federationId, signal);
      return res && !Array.isArray(res) && Array.isArray(res.roster) ? res : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  const data = query.data ?? null;
  const error = actionError || (query.isError ? getErrorMessage(query.error) : '');

  const roster = data?.roster ?? [];
  const recent = data?.talks ?? [];
  const chosen = roster.find(w => w.wrestler_id === wrestlerId);
  const titles = (data?.titles ?? []).filter(t => t.holder_id !== wrestlerId);
  const waiting = chosen?.next_talk_date && data && chosen.next_talk_date > data.game_date;

  async function talk() {
    if (!chosen) return;
    setBusy(true);
    try {
      await api.holdTalk(federationId, {
        wrestler_id: chosen.wrestler_id,
        approach,
        ...(words.trim() ? { words: words.trim() } : {}),
        ...(approach === 'promise_title_shot' && titleId ? { championship_id: titleId } : {}),
      });
      setWords('');
      setActionError('');
      await query.refetch();
    } catch (err) {
      setActionError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section aria-label="Backstage talks" className="bg-panel rounded-lg border border-gray-800 p-4 mb-4">
      <h2 className="heading-display font-semibold text-white">Backstage talks</h2>
      <p className="mt-1 text-xs text-gray-500">
        One talk per wrestler a week. Keep your promises: a broken one costs morale and they remember it.
      </p>
      {error && <p role="alert" className="mt-3 text-sm text-red-400">{error}</p>}
      {!data && !error && <Skeleton lines={2} className="mt-3" label="Loading backstage talks" />}
      {data && (
        <div className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
          <div>
            <label className="text-gray-300" htmlFor={`${id}-w`}>Wrestler</label>
            <select
              id={`${id}-w`}
              className={field}
              value={wrestlerId}
              onChange={e => setWrestlerId(e.target.value)}
            >
              <option value="">Choose a wrestler</option>
              {roster.map(w => (
                <option key={w.wrestler_id} value={w.wrestler_id}>
                  {w.name}{w.morale != null ? ` (morale ${w.morale})` : ''}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="text-gray-300" htmlFor={`${id}-a`}>Approach</label>
            <select
              id={`${id}-a`}
              className={field}
              value={approach}
              onChange={e => setApproach(e.target.value as TalkApproach)}
            >
              {(Object.keys(APPROACH_LABELS) as TalkApproach[]).map(a => (
                <option key={a} value={a}>{APPROACH_LABELS[a]}</option>
              ))}
            </select>
          </div>
          {approach === 'promise_title_shot' && (
            <div className="sm:col-span-2">
              <label className="text-gray-300" htmlFor={`${id}-t`}>Title</label>
              <select id={`${id}-t`} className={field} value={titleId} onChange={e => setTitleId(e.target.value)}>
                <option value="">Choose a title</option>
                {titles.map(t => <option key={t.id} value={t.id}>{t.name}</option>)}
              </select>
            </div>
          )}
          <div className="sm:col-span-2">
            <label className="text-gray-300" htmlFor={`${id}-s`}>What you say (optional)</label>
            <textarea
              id={`${id}-s`}
              className={field}
              maxLength={500}
              rows={2}
              value={words}
              onChange={e => setWords(e.target.value)}
            />
          </div>
          {chosen?.open_promise && <p className="text-xs text-amber-300 sm:col-span-2">{promiseText(chosen.open_promise)}</p>}
          {waiting && <p className="text-xs text-gray-400 sm:col-span-2">Next talk with {chosen?.name} on {chosen?.next_talk_date}.</p>}
          <div className="sm:col-span-2">
            <button
              type="button"
              className="rounded bg-indigo-600 px-3 py-1 text-white disabled:opacity-50"
              disabled={!chosen || busy || Boolean(waiting) || (approach === 'promise_title_shot' && !titleId)}
              onClick={talk}
            >
              Talk
            </button>
          </div>
        </div>
      )}
      {recent.length > 0 && (
        <ul className="mt-4 space-y-3">
          {recent.slice(0, 8).map(t => (
            <li key={t.id} className="rounded border border-gray-800 p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-white font-medium">{t.wrestler_name}</span>
                <div className="flex items-center gap-2">
                  <span className="text-xs text-gray-400">{t.talk_date} · {APPROACH_LABELS[t.approach]}</span>
                  <ProvenanceBadge byAi={t.voiced_by_ai} />
                </div>
              </div>
              <p className="mt-1 text-gray-300">“{t.reply}”</p>
              <p className="mt-1 text-xs text-gray-400">
                {t.outcome_label}. Morale {t.morale_change >= 0 ? '+' : ''}{t.morale_change}.
                {t.promise_kind && ` ${promiseText(t)}`}
              </p>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
