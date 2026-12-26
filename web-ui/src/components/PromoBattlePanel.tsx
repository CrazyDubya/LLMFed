import { useEffect, useId, useMemo, useState } from 'react';
import { api, type BattlePromo, type PromoBattle, type PromoBattleList, type SpokenDelivery } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import SpeakPromo from './SpeakPromo';
import { Skeleton } from './ui';

const field = 'mt-1 w-full rounded bg-surface border border-gray-700 p-1 text-white';
const MAX_CHARS = 4000;

export interface Speaker {
  id: string;
  name: string;
}

function score(value: number | null | undefined): string {
  return value == null ? '–' : value.toFixed(1);
}

function PromoBlock({ who, promo }: { who: string; promo: BattlePromo | null }) {
  if (!promo) return <p className="text-xs text-gray-500">{who} hasn't answered yet.</p>;
  return (
    <div className="rounded border border-gray-800 p-2">
      <p className="text-xs font-semibold text-gray-300">
        {who} <span className="text-gray-500">· words {score(promo.judge_score)}/5</span>
      </p>
      <p className="mt-1 whitespace-pre-line text-sm text-gray-200">{promo.content}</p>
      {promo.judge_reason && <p className="mt-1 text-xs text-gray-400">Judge: {promo.judge_reason}</p>}
    </div>
  );
}

function BattleCard({ battle, onAnswer, busy }: {
  battle: PromoBattle;
  onAnswer: (battleId: string, content: string, spoken?: SpokenDelivery) => void;
  busy: boolean;
}) {
  const [answer, setAnswer] = useState('');
  const [spoken, setSpoken] = useState<{ text: string; how: SpokenDelivery } | null>(null);
  const id = useId();
  const a = battle.challenger?.name ?? 'Challenger';
  const b = battle.opponent?.name ?? 'Opponent';
  return (
    <li className="rounded border border-gray-800 p-3" aria-label={`${a} vs ${b}`}>
      <p className="text-sm font-semibold text-white">
        {a} vs {b}
        <span className="ml-2 text-xs font-normal text-gray-500">
          {battle.status === 'open' ? `waiting for ${b}` : battle.game_date ?? ''}
        </span>
      </p>
      {battle.verdict && <p className="mt-1 text-sm text-amber-300">{battle.verdict}</p>}
      <div className="mt-2 grid gap-2 sm:grid-cols-2">
        <PromoBlock who={a} promo={battle.challenger_promo} />
        <PromoBlock who={b} promo={battle.response_promo} />
      </div>
      {battle.you_can_answer && (
        <div className="mt-2">
          <label className="text-sm text-gray-300" htmlFor={`${id}-ans`}>Your answer for {b}</label>
          <textarea
            id={`${id}-ans`}
            className={field}
            rows={4}
            maxLength={MAX_CHARS}
            value={answer}
            onChange={e => setAnswer(e.target.value)}
          />
          <SpeakPromo onHeard={(text, how) => { setAnswer(text); setSpoken({ text, how }); }} />
          <button
            type="button"
            className="mt-1 rounded bg-indigo-600 px-3 py-1 text-white disabled:opacity-50"
            disabled={busy || !answer.trim()}
            onClick={() => onAnswer(battle.id, answer.trim(), spoken?.text === answer.trim() ? spoken.how : undefined)}
          >
            Answer
          </button>
        </div>
      )}
    </li>
  );
}

/**
 * Promo battles: write a promo calling out a rival and the judge scores the
 * words. An AI-run rival answers straight away; a rival someone else plays has
 * a week to write back. A win moves heat, morale and popularity, not matches.
 */
export default function PromoBattlePanel({ worldId, speakers, dayKey, embedded = false }: {
  worldId: string;
  speakers: Speaker[];
  dayKey?: string | null;
  embedded?: boolean;
}) {
  const [data, setData] = useState<PromoBattleList | null>(null);
  const [rivals, setRivals] = useState<Speaker[]>([]);
  const [error, setError] = useState('');
  const [loadFailed, setLoadFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [speakerId, setSpeakerId] = useState('');
  const [rivalId, setRivalId] = useState('');
  const [content, setContent] = useState('');
  const [spoken, setSpoken] = useState<{ text: string; how: SpokenDelivery } | null>(null);
  const [version, setVersion] = useState(0);
  const id = useId();

  useEffect(() => {
    const controller = new AbortController();
    api.listPromoBattles(worldId, undefined, controller.signal)
      .then(res => {
        if (!controller.signal.aborted) {
          setData(res);
          setLoadFailed(false);
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setLoadFailed(true);
      });
    return () => controller.abort();
  }, [worldId, dayKey, version]);

  useEffect(() => {
    let live = true;
    api.listWrestlers(worldId, 200)
      .then(list => {
        if (live && Array.isArray(list)) setRivals(list.map((w: { id: string; name: string }) => ({ id: w.id, name: w.name })));
      })
      .catch(() => { /* rivals list is best effort */ });
    return () => { live = false; };
  }, [worldId]);

  const mine = useMemo(() => new Set(speakers.map(s => s.id)), [speakers]);
  const speaker = speakerId || (speakers.length === 1 ? speakers[0].id : '');
  const targets = rivals.filter(r => !mine.has(r.id));
  const list = Array.isArray(data?.battles) ? data.battles : [];
  const words = content.trim().split(/\s+/).filter(Boolean).length;

  async function start() {
    if (!speaker || !rivalId || !content.trim()) return;
    setBusy(true);
    try {
      await api.startPromoBattle(worldId, {
        challenger_wrestler_id: speaker, opponent_wrestler_id: rivalId, content: content.trim(),
        spoken: spoken?.text === content.trim() ? spoken.how : undefined,  // edit the words and it counts as written
      });
      setContent('');
      setVersion(v => v + 1);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  async function answer(battleId: string, text: string, how?: SpokenDelivery) {
    setBusy(true);
    try {
      await api.answerPromoBattle(worldId, battleId, text, how);
      setVersion(v => v + 1);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  return (
    <section
      aria-label="Promo battles"
      className={embedded ? '' : 'bg-panel rounded-lg border border-gray-800 p-4 mb-4'}
    >
      {!embedded && <h2 className="font-semibold text-white">Promo battles</h2>}
      <p className={embedded ? 'text-xs text-gray-500' : 'mt-1 text-xs text-gray-500'}>
        Call out a rival in your own words. The judge reads what you say: name your rival, sound like your
        character, tie in the story. An AI-run rival answers at once; a player has {data?.answer_days ?? 7} days.
      </p>
      {error && <p role="alert" className="mt-3 text-sm text-red-400">{error}</p>}
      {speakers.length > 0 && (
        <div className="mt-3 grid gap-2 text-sm sm:grid-cols-2">
          {speakers.length > 1 && (
            <div>
              <label className="text-gray-300" htmlFor={`${id}-me`}>Who speaks</label>
              <select id={`${id}-me`} className={field} value={speakerId} onChange={e => setSpeakerId(e.target.value)}>
                <option value="">Choose a wrestler</option>
                {speakers.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
              </select>
            </div>
          )}
          <div>
            <label className="text-gray-300" htmlFor={`${id}-rival`}>Rival</label>
            <select id={`${id}-rival`} className={field} value={rivalId} onChange={e => setRivalId(e.target.value)}>
              <option value="">Choose a rival</option>
              {targets.map(r => <option key={r.id} value={r.id}>{r.name}</option>)}
            </select>
          </div>
          <div className="sm:col-span-2">
            <label className="text-gray-300" htmlFor={`${id}-promo`}>Your promo</label>
            <textarea
              id={`${id}-promo`}
              className={field}
              rows={5}
              maxLength={MAX_CHARS}
              value={content}
              onChange={e => setContent(e.target.value)}
            />
            <SpeakPromo onHeard={(text, how) => { setContent(text.slice(0, MAX_CHARS)); setSpoken({ text, how }); }} />
            <p className="text-xs text-gray-500">{words} words. Around 40 to 220 lands best.</p>
          </div>
          <div className="sm:col-span-2">
            <button
              type="button"
              className="rounded bg-indigo-600 px-3 py-1 text-white disabled:opacity-50"
              disabled={busy || !speaker || !rivalId || !content.trim()}
              onClick={start}
            >
              Cut the promo
            </button>
          </div>
        </div>
      )}
      {!data && !loadFailed && <Skeleton lines={2} className="mt-3" label="Loading promo battles" />}
      {!data && loadFailed && <p className="mt-3 text-sm text-gray-500">Promo battles couldn't load just now.</p>}
      {data && list.length === 0 && (
        <p className="mt-3 text-sm text-gray-500">No promo battles yet. Cut a promo at a rival to start one.</p>
      )}
      {list.length > 0 && (
        <ul className="mt-3 space-y-2">
          {list.map(b => <BattleCard key={b.id} battle={b} onAnswer={answer} busy={busy} />)}
        </ul>
      )}
    </section>
  );
}
