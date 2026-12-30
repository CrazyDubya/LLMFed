import { useCallback, useEffect, useState } from 'react';
import { useNavigate } from 'react-router';
import {
  api, type ManagerClient, type ManagerMove, type ManagerProspect, type ManagerSkill, type MyManager, type World,
} from '../api/client';
import CheckpointsPanel from '../components/CheckpointsPanel';
import LLMPanel from '../components/LLMPanel';
import LiveFeed from '../components/LiveFeed';
import MultiplayerPanel from '../components/MultiplayerPanel';
import NotificationBell from '../components/NotificationBell';
import SchedulerControls from '../components/SchedulerControls';
import { Boundary, Button, ConfirmButton, EmptyState, PageShell } from '../components/ui';
import { useGame } from '../context/GameContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { useWorldSocket, type WorldEvent } from '../hooks/useWorldSocket';
import { useWrestlerRefresh } from '../hooks/useWrestlerRefresh';
import { getErrorMessage } from '../utils/errors';

const SKILLS: Record<ManagerSkill, string> = {
  mic_skill: 'Mic', charisma: 'Charisma', cunning: 'Cunning', interference_skill: 'Ringside tricks',
};
const money = (n: number) => `$${Math.round(n).toLocaleString()}`;
const input = 'rounded bg-surface border border-gray-700 px-2 py-1.5 text-sm text-gray-200 focus:border-amber-500 focus:outline-none';
const box = 'bg-panel rounded-lg border border-gray-800 p-4 sm:p-6 space-y-3';

type Run = (fn: () => Promise<ManagerMove>) => Promise<boolean>;

function Client({ client, worldId, busy, run }: { client: ManagerClient; worldId: string; busy: boolean; run: Run }) {
  const [writing, setWriting] = useState(false);
  const [words, setWords] = useState('');
  return (
    <li className="rounded bg-surface p-3 space-y-2">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <span className="font-medium text-white">{client.name}</span>
        <span className="text-xs text-gray-400">{client.promotion ?? 'Free agent'}{client.contract_ends && `, signed to ${client.contract_ends}`}</span>
      </div>
      <p className="text-xs text-gray-400">
        Popularity {client.popularity}, morale {client.morale ?? 50}. {client.cut}% is {money(client.weekly)} a week to you.
        {client.titles.length > 0 && <span className="text-amber-300"> Champion: {client.titles.join(', ')}.</span>}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" variant="outline" disabled={busy || client.talk_in > 0} onClick={() => setWriting(v => !v)}>
          {client.talk_in > 0 ? `Speak again in ${client.talk_in}d` : 'Speak for them'}
        </Button>
        <Button size="sm" variant="outline" disabled={busy || client.pitch_in > 0 || !client.promotion}
          onClick={() => void run(() => api.pitchClient(worldId, client.id))}>
          {client.pitch_in > 0 ? `Push again in ${client.pitch_in}d` : 'Push for a title shot'}
        </Button>
        <ConfirmButton label="Let go" question={`Let ${client.name} go?`} disabled={busy}
          className="rounded border border-gray-700 px-3 py-1.5 text-sm text-gray-300 hover:border-red-700 disabled:opacity-50"
          onConfirm={() => void run(() => api.dropClient(worldId, client.id))} />
      </div>
      {writing && client.talk_in === 0 && (
        <form className="space-y-2" onSubmit={async e => {
          e.preventDefault();
          if (await run(() => api.talkForClient(worldId, client.id, words))) { setWriting(false); setWords(''); }
        }}>
          <label className="block text-xs text-gray-400" htmlFor={`talk-${client.id}`}>What you say for {client.name}</label>
          <textarea id={`talk-${client.id}`} value={words} maxLength={2000} onChange={e => setWords(e.target.value)}
            className={`${input} h-24 w-full resize-y`} />
          <Button type="submit" size="sm" disabled={busy || !words.trim()}>Take the mic</Button>
        </form>
      )}
    </li>
  );
}

function Prospects({ worldId, me, busy, run }: { worldId: string; me: MyManager; busy: boolean; run: Run }) {
  const [search, setSearch] = useState('');
  const [cut, setCut] = useState(me.cut.fair);
  const [found, setFound] = useState<ManagerProspect[] | null>(null);
  useEffect(() => {
    const controller = new AbortController();
    const wait = setTimeout(() => {
      api.getProspects(worldId, search, controller.signal)
        .then(rows => { if (!controller.signal.aborted && Array.isArray(rows)) setFound(rows); })
        .catch(() => { if (!controller.signal.aborted) setFound([]); });
    }, search ? 250 : 0);
    return () => { clearTimeout(wait); controller.abort(); };
  }, [worldId, search, me]);
  const full = me.clients.length >= me.room;
  return (
    <section aria-labelledby="prospects" className={box}>
      <h2 id="prospects" className="heading-display text-white font-medium">Who needs a manager</h2>
      <div className="flex flex-wrap items-center gap-3 text-xs text-gray-400">
        <input type="search" aria-label="Search wrestlers" placeholder="Search" value={search}
          onChange={e => setSearch(e.target.value)} className={input} />
        <label className="flex items-center gap-2">Your cut
          <input type="number" min={me.cut.min} max={me.cut.max} value={cut} onChange={e => setCut(Number(e.target.value))}
            className={`${input} w-16`} />%
        </label>
      </div>
      <p className="text-xs text-gray-500">
        {full ? `Your name carries ${me.room} clients for now.` : `The odds are for ${me.cut.fair}%. Ask for more and they drop.`}
      </p>
      {found?.length === 0 && <p className="text-sm text-gray-400">Nobody fits that.</p>}
      <ul className="space-y-2">
        {found?.map(p => (
          <li key={p.id} className="flex flex-wrap items-center justify-between gap-2 rounded bg-surface p-2 text-sm">
            <div className="min-w-0">
              <span className="text-gray-200">{p.name}</span>
              <span className="block text-xs text-gray-400">{p.promotion ?? 'Free agent'}, popularity {p.popularity}, mic {p.mic_skill}: {p.odds}</span>
            </div>
            <Button size="sm" variant="outline" disabled={busy || full || p.ask_in > 0 || !(cut >= me.cut.min && cut <= me.cut.max)}
              onClick={() => void run(() => api.approachClient(worldId, p.id, cut))}>
              {p.ask_in > 0 ? `Asked, ${p.ask_in}d` : 'Make an offer'}
            </Button>
          </li>
        ))}
      </ul>
    </section>
  );
}

/** Play as a manager: clients, prospects, lessons and the money. */
export default function ManagerDashboard() {
  const { worldId, playerId, playerType, clearGame } = useGame();
  const navigate = useNavigate();
  const [me, setMe] = useState<MyManager | null>(null);
  const [world, setWorld] = useState<World | null>(null);
  const [canAdvance, setCanAdvance] = useState(true);
  const [busy, setBusy] = useState(false);
  const [said, setSaid] = useState('');
  const [error, setError] = useState('');
  const seat = playerType === 'manager' ? playerId : null;
  const managerName = me?.manager.name?.trim();
  useDocumentTitle(managerName || 'Manager Dashboard', managerName ? 'Manager' : null);

  const load = useCallback(async (id: string) => {
    const [w, m] = await Promise.all([api.getWorld(id), api.getMyManager(id)]);
    return () => { setWorld(w); setMe(m); };
  }, []);
  const { advancing, advanceDay, onTick, onShowCompleted, onReconnect } = useWrestlerRefresh(worldId, seat, load, setError);
  const { connected, eventStore } = useWorldSocket(worldId, {
    onTick: (event: WorldEvent) => { if (!event.world_id || event.world_id === worldId) onTick(event); },
    onShowCompleted,
    onReconnect,
  });

  const run: Run = async fn => {
    setBusy(true);
    setError('');
    try {
      const got = await fn();
      setMe(got.me);
      setSaid(got.reason ? `${got.text} ${got.reason}` : got.text);
      return true;
    } catch (e) {
      setError(getErrorMessage(e));
      return false;
    } finally {
      setBusy(false);
    }
  };

  if (!worldId || !seat) {
    return (
      <PageShell mainClassName="p-8 text-center text-gray-400">
        No active game. <button onClick={() => navigate('/setup')} className="text-amber-400">Start a new game</button>
      </PageShell>
    );
  }
  const waiting = busy || advancing;
  const header = (
    <header className="bg-panel border-b border-gray-800 px-4 sm:px-6 py-4">
      <div className="max-w-7xl mx-auto flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-amber-400">{me?.manager.name ?? 'Your agency'}</h1>
          <p className="text-sm text-gray-400">Manager Mode | {world?.current_game_date ?? '...'}{me && ` | ${money(me.money)}`}</p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {canAdvance && (
            <>
              <Button disabled={waiting} onClick={() => void advanceDay(1)}>{advancing ? 'Advancing...' : 'Next Day'}</Button>
              <Button variant="secondary" disabled={waiting} onClick={() => void advanceDay(7)}>Next Week</Button>
            </>
          )}
          <NotificationBell />
          <button onClick={() => { clearGame(); navigate('/setup'); }} className="px-2 py-2 text-gray-500 hover:text-gray-300 text-sm">Exit</button>
        </div>
      </div>
    </header>
  );

  return (
    <PageShell header={header} mainClassName="max-w-7xl mx-auto px-4 sm:px-6 py-6 grid gap-4 lg:grid-cols-3">
        <div className="lg:col-span-2 space-y-4">
          {error && <p role="alert" className="rounded border border-red-800 bg-red-900/30 p-3 text-sm text-red-300">{error}</p>}
          {said && <p role="status" className="rounded border border-gray-800 bg-panel p-3 text-sm text-gray-200">{said}</p>}
          {me && (
            <>
              <section aria-labelledby="clients" className={box}>
                <h2 id="clients" className="heading-display text-white font-medium">Your clients ({me.clients.length} of {me.room})</h2>
                {me.clients.length === 0 && me.waiting.length === 0
                  ? <EmptyState title="Nobody yet">Make an offer below. Smaller names say yes sooner, and a client who wins a title makes your name.</EmptyState>
                  : <ul className="space-y-2">{me.clients.map(c => <Client key={c.id} client={c} worldId={worldId} busy={waiting} run={run} />)}</ul>}
                {me.waiting.map(w => <p key={w.id} className="text-sm text-gray-400">{w.name} is thinking over your offer of {w.cut}%.</p>)}
              </section>
              <Prospects worldId={worldId} me={me} busy={waiting} run={run} />
            </>
          )}
          <Boundary name="live feed"><LiveFeed eventStore={eventStore} connected={connected} /></Boundary>
        </div>

        <div className="space-y-4">
          {me && (
            <section aria-labelledby="you" className={box}>
              <h2 id="you" className="heading-display text-white font-medium">You</h2>
              <p className="text-sm text-gray-300">Name in the business: {me.standing} of 100. Earned so far: {money(me.earned)}.</p>
              <ul className="space-y-2">
                {me.lesson.skills.map(skill => (
                  <li key={skill} className="flex items-center justify-between gap-2 text-sm text-gray-300">
                    <span>{SKILLS[skill]} {me.manager[skill]}</span>
                    <Button size="sm" variant="outline" aria-label={`Lesson: ${SKILLS[skill]}`}
                      disabled={waiting || me.lesson.wait > 0 || me.money < me.lesson.cost}
                      onClick={() => void run(() => api.managerLesson(worldId, skill))}>+2</Button>
                  </li>
                ))}
              </ul>
              <p className="text-xs text-gray-500">
                {me.lesson.wait > 0 ? `Next lesson in ${me.lesson.wait} days.` : `One lesson a week, ${money(me.lesson.cost)}.`}
              </p>
            </section>
          )}
          {me && me.log.length > 0 && (
            <section aria-labelledby="lately" className={box}>
              <h2 id="lately" className="heading-display text-white font-medium">Lately</h2>
              <ul className="space-y-1 text-sm text-gray-300">
                {me.log.slice(0, 10).map((l, i) => <li key={i}><span className="text-xs text-gray-500">{l.date}</span> {l.text}</li>)}
              </ul>
            </section>
          )}
          <Boundary name="multiplayer"><MultiplayerPanel worldId={worldId} dayKey={world?.current_game_date} onTurnChange={t => setCanAdvance(!t.shared || t.can_advance)} /></Boundary>
          <Boundary name="scheduler controls"><SchedulerControls /></Boundary>
          <Boundary name="checkpoints"><CheckpointsPanel worldId={worldId} /></Boundary>
          <Boundary name="AI settings"><LLMPanel worldId={worldId} /></Boundary>
          <Button variant="outline" className="w-full" onClick={() => navigate('/shows')}>Shows and results</Button>
        </div>
    </PageShell>
  );
}
