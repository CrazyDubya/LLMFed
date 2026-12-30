import { SectionHeading } from './ui';
import { useCallback, useEffect, useRef, useState } from 'react';
import { inviteLink } from '../utils/inviteLink';
import { api, type InviteRole, type LeagueClock, type TickMode, type TurnStatus, type WorldInvite } from '../api/client';
import { useRealtimeOptional } from '../context/RealtimeContext';
import { getErrorMessage } from '../utils/errors';
import { Button } from './ui';

interface MultiplayerPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the ready marks are read again. */
  dayKey?: string | null;
  /** Shared turn status from the parent page; skips duplicate GET /turn when provided. */
  turn?: TurnStatus | null;
  /** Told each time the turn status is read, so the page can hide controls the player can't use. */
  onTurnChange?: (turn: TurnStatus) => void;
}

const MODE_LABELS: Record<TickMode, { label: string; hint: string }> = {
  host: { label: 'Host advances', hint: 'Only the host moves the day on.' },
  ready: { label: 'Ready check', hint: 'The day moves on once every player is ready.' },
};

const ROLE_LABELS: Record<InviteRole, string> = { player: 'Play', watch: 'Watch' };

/** League clock paces a host can pick: real hours between deadlines, game days per move. */
export const CLOCK_PACES = [
  { key: '24-7', every_hours: 24, days: 7, label: '1 game week each day' },
  { key: '12-7', every_hours: 12, days: 7, label: '1 game week every 12 hours' },
  { key: '48-7', every_hours: 48, days: 7, label: '1 game week every 2 days' },
  { key: '24-1', every_hours: 24, days: 1, label: '1 game day each day' },
] as const;

/** "5h 20m", "40m", "under a minute". */
export function timeLeft(seconds: number): string {
  if (seconds < 60) return 'under a minute';
  const hours = Math.floor(seconds / 3600);
  const minutes = Math.floor((seconds % 3600) / 60);
  return hours ? `${hours}h ${minutes}m` : `${minutes}m`;
}

/** One line on when the world moves next, for every player. */
export function clockLine(clock: LeagueClock): string {
  const step = clock.days === 1 ? '1 day' : `${clock.days} days`;
  const when = clock.seconds_left ? `in ${timeLeft(clock.seconds_left)}` : 'at the next check';
  return `The world moves on ${step} ${when} unless it moves sooner. Autopilot books empty cards and `
    + 'answers requests for any promoter who isn\'t ready.';
}

const panelClass = 'bg-inset border border-gray-800 rounded-lg p-4';
const smallButton = 'px-2.5 py-1 text-xs font-semibold rounded transition-colors disabled:opacity-50';

/** Who advances the day in a shared world, who is ready, and (for the host) the world's invites. */
export default function MultiplayerPanel({ worldId, dayKey, turn: turnProp, onTurnChange }: MultiplayerPanelProps) {
  const realtime = useRealtimeOptional();
  const hasTurnProp = turnProp !== undefined;
  const [localTurn, setLocalTurn] = useState<TurnStatus | null>(turnProp ?? null);
  const [invites, setInvites] = useState<WorldInvite[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [days, setDays] = useState(1);
  const [inviteRole, setInviteRole] = useState<InviteRole>('player');
  const [copied, setCopied] = useState<string | null>(null);
  const inFlight = useRef(false);
  const onTurnChangeRef = useRef(onTurnChange);

  const syncNonce = realtime?.syncNonceByWorld[worldId] ?? 0;
  const setTurnForWorld = realtime?.setTurnForWorld;
  const registerWorldTarget = realtime?.registerWorldTarget;
  const turn = realtime?.turnByWorld[worldId] ?? localTurn;

  useEffect(() => {
    if (!registerWorldTarget) return;
    return registerWorldTarget(worldId);
  }, [registerWorldTarget, worldId]);

  const applyTurn = useCallback((next: TurnStatus) => {
    setLocalTurn(next);
    setTurnForWorld?.(worldId, next);
  }, [worldId, setTurnForWorld]);

  useEffect(() => {
    onTurnChangeRef.current = onTurnChange;
  }, [onTurnChange]);

  useEffect(() => {
    if (hasTurnProp) {
      setLocalTurn(turnProp ?? null);
      setError(null);
    }
  }, [hasTurnProp, turnProp]);

  const updateTurn = useCallback((next: TurnStatus) => {
    applyTurn(next);
    if (next && typeof next.shared === 'boolean') onTurnChangeRef.current?.(next);
  }, [applyTurn]);

  const sharedHost = Boolean(turnProp?.shared && turnProp.is_host);

  useEffect(() => {
    const controller = new AbortController();
    if (hasTurnProp) {
      if (sharedHost) {
        api.listInvites(worldId, controller.signal)
          .then(list => {
            if (!controller.signal.aborted) setInvites(Array.isArray(list) ? list : []);
          })
          .catch(err => {
            if (!controller.signal.aborted) setError(`Could not load turn status: ${getErrorMessage(err)}`);
          });
      }
      return () => controller.abort();
    }
    api.getTurn(worldId, controller.signal)
      .then(next => {
        if (controller.signal.aborted) return;
        updateTurn(next);
        setError(null);
        if (next?.shared && next.is_host) {
          return api.listInvites(worldId, controller.signal).then(list => {
            if (!controller.signal.aborted) setInvites(Array.isArray(list) ? list : []);
          });
        }
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(`Could not load turn status: ${getErrorMessage(err)}`);
      });
    return () => controller.abort();
  }, [worldId, dayKey, hasTurnProp, sharedHost, updateTurn, syncNonce]);

  const run = useCallback(async (key: string, action: () => Promise<void>) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(key);
    setError(null);
    setNote(null);
    try {
      await action();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      inFlight.current = false;
      setBusy(null);
    }
  }, []);

  if (error && !turn) {
    return (
      <div className={panelClass}>
        <SectionHeading as="h2" variant="panel" className="text-sm font-semibold text-gray-300 mb-2">Shared World</SectionHeading>
        <p role="alert" className="text-xs text-red-400">{error}</p>
      </div>
    );
  }
  if (!turn?.shared) return null;

  const others = turn.players.filter(p => !p.is_you);
  const waitingOn = turn.players.filter(p => !p.ready).map(p => (p.is_you ? 'you' : p.name));

  const markReady = () => run('ready', async () => {
    const result = await api.markReady(worldId, days);
    updateTurn(result.turn);
    setNote(result.advanced ? 'Everyone was ready, so the day moved on.' : 'You are ready.');
  });
  const unmarkReady = () => run('unready', async () => {
    updateTurn(await api.unmarkReady(worldId));
  });
  const setMode = (mode: TickMode) => run(`mode-${mode}`, async () => {
    updateTurn(await api.setTickMode(worldId, mode));
  });
  const clock = turn.league_clock ?? null;
  const paceKey = clock ? `${clock.every_hours}-${clock.days}` : '24-7';
  const setClock = (on: boolean, key: string = paceKey) => run('clock', async () => {
    const pace = CLOCK_PACES.find(p => p.key === key) ?? CLOCK_PACES[0];
    updateTurn(await api.setLeagueClock(worldId, { on, every_hours: pace.every_hours, days: pace.days }));
  });
  const createInvite = () => run('invite', async () => {
    const invite = await api.createInvite(worldId, { role: inviteRole });
    setInvites(current => [invite, ...current]);
    setNote(`New ${ROLE_LABELS[invite.role].toLowerCase()} invite: ${invite.code}`);
  });
  const copyLink = async (invite: WorldInvite) => {
    const link = inviteLink(invite.code);
    try {
      await navigator.clipboard.writeText(link);
      setCopied(invite.id);
    } catch {
      // No clipboard (an old browser, or not allowed): show the link to copy by hand.
      setNote(`Invite link: ${link}`);
    }
  };
  const revokeInvite = (invite: WorldInvite) => run(`revoke-${invite.id}`, async () => {
    const updated = await api.revokeInvite(worldId, invite.id);
    setInvites(current => current.map(i => (i.id === updated.id ? updated : i)));
  });

  return (
    <div className={panelClass} data-testid="multiplayer-panel">
      <div className="flex items-center justify-between mb-3">
        <SectionHeading as="h2" variant="panel" className="text-sm font-semibold text-gray-300">Shared World</SectionHeading>
        <span className="text-xs text-gray-500">{turn.is_host ? 'You host' : 'Guest'}</span>
      </div>

      {error && (
        <p role="alert" className="mb-3 p-2 bg-red-900/20 border border-red-800/50 rounded text-xs text-red-400">{error}</p>
      )}
      {note && <p role="status" className="mb-3 text-xs text-green-400">{note}</p>}

      <p className="text-xs text-gray-400 mb-2">
        {MODE_LABELS[turn.tick_mode].hint}
        {turn.tick_mode === 'ready' && waitingOn.length > 0 && ` Waiting on ${waitingOn.join(', ')}.`}
      </p>

      <ul className="space-y-1 mb-3" aria-label="Players">
        {turn.players.map(p => (
          <li key={`${p.name}-${p.player_type}`} className="flex items-center justify-between text-sm">
            <span className="text-gray-300 truncate">
              {p.name}
              {p.is_you && <span className="text-gray-500"> (you)</span>}
              {p.is_host && <span className="text-amber-400 text-xs"> host</span>}
            </span>
            {turn.tick_mode === 'ready' && (
              <span className={`text-xs ${p.ready ? 'text-green-400' : 'text-gray-500'}`}>
                {p.ready ? `Ready${p.days && p.days > 1 ? ` for ${p.days} days` : ''}` : 'Not ready'}
              </span>
            )}
          </li>
        ))}
      </ul>
      {others.length === 0 && (
        <p className="text-xs text-gray-500 mb-3">Nobody else has joined yet.</p>
      )}

      {turn.tick_mode === 'ready' && (
        <div className="flex items-center gap-2 mb-3">
          {turn.you_are_ready ? (
            <button
              type="button"
              onClick={unmarkReady}
              disabled={busy !== null}
              className={`${smallButton} bg-gray-800 hover:bg-gray-700 text-gray-200`}
            >
              Not ready yet
            </button>
          ) : (
            <>
              <label className="text-xs text-gray-400 flex items-center gap-1">
                Days
                <select
                  aria-label="Days to advance"
                  value={days}
                  onChange={e => setDays(Number(e.target.value))}
                  className="bg-surface border border-gray-700 rounded text-gray-200 text-xs px-1 py-0.5"
                >
                  {[1, 2, 3, 7].map(d => <option key={d} value={d}>{d}</option>)}
                </select>
              </label>
              <Button
                variant="primary"
                size="xs"
                onClick={markReady}
                disabled={busy !== null}
              >
                I'm ready
              </Button>
            </>
          )}
        </div>
      )}
      {turn.tick_mode === 'host' && !turn.is_host && (
        <p className="text-xs text-gray-500 mb-3">The host moves the day on in this world.</p>
      )}
      {clock?.on && (
        <p className="text-xs text-amber-300 mb-3" data-testid="league-clock-line">{clockLine(clock)}</p>
      )}

      {turn.is_host && (
        <div className="border-t border-gray-800 pt-3 space-y-3">
          <fieldset className="flex gap-2">
            <legend className="sr-only">How the day advances</legend>
            {(Object.keys(MODE_LABELS) as TickMode[]).map(mode => (
              <button
                key={mode}
                type="button"
                aria-pressed={turn.tick_mode === mode}
                onClick={() => turn.tick_mode !== mode && setMode(mode)}
                disabled={busy !== null}
                className={`${smallButton} ${turn.tick_mode === mode
                  ? 'bg-amber-600 text-white'
                  : 'bg-gray-800 hover:bg-gray-700 text-gray-300'}`}
              >
                {MODE_LABELS[mode].label}
              </button>
            ))}
          </fieldset>

          <div className="flex flex-wrap items-center gap-2">
            <label className="flex items-center gap-1.5 text-xs text-gray-300">
              <input
                type="checkbox"
                checked={Boolean(clock?.on)}
                onChange={e => setClock(e.target.checked)}
                disabled={busy !== null}
                className="accent-amber-500"
              />
              League clock
            </label>
            <select
              aria-label="League clock pace"
              value={CLOCK_PACES.some(p => p.key === paceKey) ? paceKey : '24-7'}
              onChange={e => setClock(Boolean(clock?.on), e.target.value)}
              disabled={busy !== null || !clock?.on}
              className="bg-surface border border-gray-700 rounded text-gray-200 text-xs px-1 py-1 disabled:opacity-50"
            >
              {CLOCK_PACES.map(p => <option key={p.key} value={p.key}>{p.label}</option>)}
            </select>
          </div>

          <div>
            <div className="flex items-center gap-2 mb-2">
              <select
                aria-label="Invite type"
                value={inviteRole}
                onChange={e => setInviteRole(e.target.value as InviteRole)}
                className="bg-surface border border-gray-700 rounded text-gray-200 text-xs px-1 py-1"
              >
                <option value="player">To play</option>
                <option value="watch">To watch</option>
              </select>
              <button
                type="button"
                onClick={createInvite}
                disabled={busy !== null}
                className={`${smallButton} bg-gray-800 hover:bg-gray-700 text-amber-400`}
              >
                New invite
              </button>
            </div>
            <p className="text-xs text-gray-400 mb-2">
              Send a friend an invite's link. It opens this world for them, ready to join or watch.
            </p>
            <ul className="space-y-1" aria-label="Invites">
              {invites.map(invite => (
                <li key={invite.id} className="flex items-center justify-between gap-2 text-xs">
                  <span className="text-gray-300 truncate">
                    <span className="font-mono">{invite.code}</span>
                    <span className="text-gray-500"> · {ROLE_LABELS[invite.role]} · {invite.state}</span>
                  </span>
                  {invite.state === 'open' && (
                    <span className="flex shrink-0 items-center gap-3">
                      <button
                        type="button"
                        onClick={() => copyLink(invite)}
                        aria-label={`Copy link for invite ${invite.code}`}
                        className="text-amber-400 hover:text-amber-300"
                      >
                        {copied === invite.id ? 'Copied' : 'Copy link'}
                      </button>
                      <button
                        type="button"
                        onClick={() => revokeInvite(invite)}
                        disabled={busy !== null}
                        aria-label={`Cancel invite ${invite.code}`}
                        className="text-gray-500 hover:text-red-400 disabled:opacity-50"
                      >
                        Cancel
                      </button>
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </div>
        </div>
      )}
    </div>
  );
}
