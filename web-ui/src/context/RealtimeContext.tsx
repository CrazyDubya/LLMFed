import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from 'react';
import { useLocation } from 'react-router-dom';
import { useQueryClient } from '@tanstack/react-query';
import {
  api,
  type LiveReaction,
  type LiveShow,
  type LiveTonight,
  type NotificationInbox,
  type NotificationItem,
  type TurnStatus,
  type World,
} from '../api/client';
import { useAuth } from './AuthContext';
import type { WorldEvent } from '../hooks/useWorldSocket';

// Must stay below the server's 60-second heartbeat timeout.
const HEARTBEAT_INTERVAL_MS = 25_000;
const MAX_INBOX_ITEMS = 30;
const REACTION_LABELS: Record<string, string> = {
  cheer: 'Cheer',
  boo: 'Boo',
  fire: 'Fire',
  sleep: 'Snooze',
};

export interface WorldActivitySummary {
  activeShowName: string | null;
  watchers: number | null;
  lastTurnUpdate: string | null;
  lastReaction: string | null;
}

export type ConnectionState = 'connected' | 'reconnecting' | 'offline';

export interface WorldSocketListener {
  onMessage?: (event: WorldEvent) => void;
  onTick?: (event: WorldEvent) => void;
  onShowCompleted?: (event: WorldEvent) => void;
  onReconnect?: () => void;
}

export interface RealtimeContextValue {
  /** Active world currently connected on /ws/{worldId}. */
  activeWorldId: string | null;
  worldConnected: boolean;
  worldConnectionState: ConnectionState;
  userConnected: boolean;
  userConnectionState: ConnectionState;
  lastEvent: WorldEvent | null;
  eventLog: WorldEvent[];
  /** User alert inbox kept live over /ws/user with zero steady-state polling. */
  inbox: NotificationInbox;
  setInbox: (next: NotificationInbox) => void;
  refreshNotifications: () => Promise<void>;
  /** Delta-patched per-world caches. */
  turnByWorld: Record<string, TurnStatus>;
  setTurnForWorld: (worldId: string, turn: TurnStatus) => void;
  liveTonightByWorld: Record<string, LiveTonight[]>;
  setLiveTonightForWorld: (worldId: string, shows: LiveTonight[]) => void;
  liveShowsByWorld: Record<string, Record<string, LiveShow>>;
  setLiveShowForWorld: (worldId: string, show: LiveShow) => void;
  /** Count of live reaction deltas received per `${showId}:${segmentId}` during this session. */
  liveReactionDeltas: Record<string, number>;
  /** Summary of recent live activity per world for LiveActivityStrip. */
  activityByWorld: Record<string, WorldActivitySummary>;
  /** Incremented ONLY on sequence gap or reconnect to trigger one snapshot sync. */
  syncNonceByWorld: Record<string, number>;
  /** Incremented on league_rules_delta / deal_host_decided or snapshot sync. */
  leagueNonceByWorld: Record<string, number>;
  /** Register an explicit world subscription (e.g. WatchPage, CardBuilderPage). */
  registerWorldTarget: (worldId: string) => () => void;
  /** Register a mounted alert UI consumer (NotificationBell) to activate /ws/user. */
  registerAlertConsumer: () => () => void;
  /** Subscribe to raw world events on the shared world socket. */
  subscribeWorldEvents: (worldId: string, listener: WorldSocketListener) => () => void;
  sendWorldMessage: (msg: object) => void;
}

const RealtimeContext = createContext<RealtimeContextValue | null>(null);

function wsUrl(path: string): string {
  const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
  return `${protocol}//${window.location.host}${path}`;
}

function watchWorldFromPath(pathname: string): string | null {
  const match = pathname.match(/^\/watch\/([^/]+)/);
  return match ? decodeURIComponent(match[1]) : null;
}

function mergeLiveShow(existing: LiveShow | undefined, incoming: LiveShow): LiveShow {
  return {
    ...incoming,
    // Preserve the promoter's private bench from their own REST response; shared deltas omit it.
    bench: incoming.bench !== undefined ? incoming.bench : (existing?.bench ?? []),
  };
}

function applyInboxNotification(prev: NotificationInbox, item: NotificationItem): NotificationInbox {
  const exists = prev.items.some((existing) => existing.id === item.id);
  const items = exists
    ? prev.items.map((existing) => (existing.id === item.id ? item : existing))
    : [item, ...prev.items].slice(0, MAX_INBOX_ITEMS);
  const unread = exists ? prev.unread : prev.unread + (item.read ? 0 : 1);
  return { unread, items };
}

function applyInboxRead(prev: NotificationInbox, ids?: string[] | null): NotificationInbox {
  const idSet = Array.isArray(ids) ? new Set(ids) : null;
  let newlyRead = 0;
  const items = prev.items.map((item) => {
    if (!item.read && (idSet === null || idSet.has(item.id))) {
      newlyRead += 1;
      return { ...item, read: true };
    }
    return item;
  });
  const unread = idSet === null ? 0 : Math.max(0, prev.unread - newlyRead);
  return { unread, items };
}

export function RealtimeProvider({ children }: { children: ReactNode }) {
  const { token, user } = useAuth();
  const location = useLocation();
  const queryClient = useQueryClient();

  const [activeWorldId, setActiveWorldId] = useState<string | null>(() => watchWorldFromPath(location.pathname));
  const [alertConsumers, setAlertConsumers] = useState(0);
  const routeWatchWorldId = watchWorldFromPath(location.pathname);
  const worldTargetsRef = useRef<string[]>([]);
  const routeWatchWorldIdRef = useRef<string | null>(routeWatchWorldId);
  routeWatchWorldIdRef.current = routeWatchWorldId;
  const authRef = useRef<{ token: string | null; hasUser: boolean }>({ token, hasUser: Boolean(user) });
  authRef.current = { token, hasUser: Boolean(user) };
  const activeWorldIdRef = useRef<string | null>(activeWorldId);
  const connectedWorldKeyRef = useRef<string | null>(null);
  const disconnectWorldRef = useRef<(() => void) | null>(null);

  const [worldConnectionState, setWorldConnectionState] = useState<ConnectionState>('offline');
  const [userConnectionState, setUserConnectionState] = useState<ConnectionState>('offline');
  const [socketState, setSocketState] = useState<{
    worldId: string | null;
    lastEvent: WorldEvent | null;
    eventLog: WorldEvent[];
  }>({ worldId: null, lastEvent: null, eventLog: [] });

  const [inbox, setInboxState] = useState<NotificationInbox>({ unread: 0, items: [] });
  const [turnByWorld, setTurnByWorld] = useState<Record<string, TurnStatus>>({});
  const [liveTonightByWorld, setLiveTonightByWorld] = useState<Record<string, LiveTonight[]>>({});
  const [liveShowsByWorld, setLiveShowsByWorld] = useState<Record<string, Record<string, LiveShow>>>({});
  const [liveReactionDeltas, setLiveReactionDeltas] = useState<Record<string, number>>({});
  const [activityByWorld, setActivityByWorld] = useState<Record<string, WorldActivitySummary>>({});
  const [syncNonceByWorld, setSyncNonceByWorld] = useState<Record<string, number>>({});
  const [leagueNonceByWorld, setLeagueNonceByWorld] = useState<Record<string, number>>({});

  const worldWsRef = useRef<WebSocket | null>(null);
  const worldSeqRef = useRef<Record<string, number | null>>({});
  const userSeqRef = useRef<number | null>(null);
  const listenersRef = useRef<Map<string, Set<WorldSocketListener>>>(new Map());

  const setInbox = useCallback((next: NotificationInbox) => {
    setInboxState(next);
    queryClient.setQueryData(['notifications'], next);
  }, [queryClient]);

  const refreshNotifications = useCallback(async () => {
    if (!token) return;
    try {
      const next = await api.getNotifications();
      setInboxState(next);
      queryClient.setQueryData(['notifications'], next);
    } catch {
      // Keep current inbox state if transient error occurs.
    }
  }, [token, queryClient]);

  const setTurnForWorld = useCallback((worldId: string, turn: TurnStatus) => {
    setTurnByWorld((prev) => ({ ...prev, [worldId]: turn }));
    queryClient.setQueryData(['turnStatus', worldId], turn);
  }, [queryClient]);

  const setLiveTonightForWorld = useCallback((worldId: string, shows: LiveTonight[]) => {
    setLiveTonightByWorld((prev) => ({ ...prev, [worldId]: shows }));
    queryClient.setQueryData(['liveTonight', worldId], { shows });
  }, [queryClient]);

  const setLiveShowForWorld = useCallback((worldId: string, show: LiveShow) => {
    setLiveShowsByWorld((prev) => ({
      ...prev,
      [worldId]: { ...(prev[worldId] ?? {}), [show.show_id]: show },
    }));
    queryClient.setQueryData(['liveShow', worldId, show.show_id], show);
  }, [queryClient]);

  const triggerWorldSnapshotSync = useCallback((worldId: string) => {
    setSyncNonceByWorld((prev) => ({ ...prev, [worldId]: (prev[worldId] ?? 0) + 1 }));
    setLeagueNonceByWorld((prev) => ({ ...prev, [worldId]: (prev[worldId] ?? 0) + 1 }));
    void queryClient.invalidateQueries({ queryKey: ['watchWorld', worldId] });
    void queryClient.invalidateQueries({ queryKey: ['watchNews', worldId] });
    void queryClient.invalidateQueries({ queryKey: ['watchShows', worldId] });
  }, [queryClient]);

  const updateActivity = useCallback((worldId: string, patch: Partial<WorldActivitySummary>) => {
    setActivityByWorld((prev) => {
      const current = prev[worldId] ?? {
        activeShowName: null,
        watchers: null,
        lastTurnUpdate: null,
        lastReaction: null,
      };
      return { ...prev, [worldId]: { ...current, ...patch } };
    });
  }, []);

  const connectWorld = useCallback((worldId: string | null) => {
    const { token: currentToken, hasUser } = authRef.current;
    const nextKey = currentToken && hasUser && worldId ? `${currentToken}::${worldId}` : null;
    if (connectedWorldKeyRef.current === nextKey) return;

    disconnectWorldRef.current?.();
    disconnectWorldRef.current = null;
    connectedWorldKeyRef.current = nextKey;

    if (!currentToken || !hasUser || !worldId) {
      setWorldConnectionState('offline');
      worldWsRef.current = null;
      return;
    }

    let disposed = false;
    let ws: WebSocket | null = null;
    let retryCount = 0;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    let heartbeatTimer: ReturnType<typeof setInterval> | undefined;

    const stopHeartbeat = () => {
      if (heartbeatTimer !== undefined) {
        clearInterval(heartbeatTimer);
        heartbeatTimer = undefined;
      }
    };

    const openSocket = (isReconnect = false) => {
      if (disposed) return;
      if (isReconnect) setWorldConnectionState('reconnecting');
      const socket = new WebSocket(wsUrl(`/ws/${worldId}`), ['bearer', currentToken]);
      ws = socket;
      worldWsRef.current = socket;

      socket.onopen = () => {
        if (disposed) {
          socket.close();
          return;
        }
        setWorldConnectionState('connected');
        retryCount = 0;
        worldSeqRef.current[worldId] = null;
        heartbeatTimer = setInterval(() => {
          if (socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ type: 'ping' }));
          }
        }, HEARTBEAT_INTERVAL_MS);
        if (isReconnect) {
          triggerWorldSnapshotSync(worldId);
          listenersRef.current.get(worldId)?.forEach((listener) => listener.onReconnect?.());
        }
      };

      socket.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data) as WorldEvent;
          if (data.type === 'pong') return;

          setSocketState((prev) => ({
            worldId,
            lastEvent: data,
            eventLog: [data, ...(prev.worldId === worldId ? prev.eventLog : [])].slice(0, 200),
          }));

          // Sequence gap detection (ignore control frames without seq)
          if (typeof data.seq === 'number') {
            const prevSeq = worldSeqRef.current[worldId] ?? null;
            worldSeqRef.current[worldId] = data.seq;
            if (prevSeq !== null && data.seq !== prevSeq + 1) {
              triggerWorldSnapshotSync(worldId);
            }
          }

          // Patch caches in place based on delta event type
          if (data.type === 'live_show_started' || data.type === 'live_segment_done' || data.type === 'live_audible_called') {
            const incomingShow = data.show as LiveShow | undefined;
            const watchers = typeof data.watchers === 'number' ? data.watchers : null;
            if (incomingShow && incomingShow.show_id) {
              setLiveShowsByWorld((prev) => {
                const worldShows = prev[worldId] ?? {};
                const merged = mergeLiveShow(worldShows[incomingShow.show_id], incomingShow);
                queryClient.setQueryData(['liveShow', worldId, incomingShow.show_id], merged);
                return { ...prev, [worldId]: { ...worldShows, [incomingShow.show_id]: merged } };
              });
              setLiveTonightByWorld((prev) => {
                const current = prev[worldId] ?? [];
                let updated: LiveTonight[];
                if (incomingShow.status === 'finished' || incomingShow.status === 'canceled') {
                  updated = current.filter((item) => item.show_id !== incomingShow.show_id);
                } else {
                  const entry: LiveTonight = {
                    show_id: incomingShow.show_id,
                    name: incomingShow.name,
                    game_date: incomingShow.game_date,
                    status: incomingShow.status === 'live' ? 'live' : 'not_started',
                    yours: Boolean(incomingShow.you_run_it),
                  };
                  const exists = current.some((item) => item.show_id === entry.show_id);
                  updated = exists
                    ? current.map((item) => (item.show_id === entry.show_id ? entry : item))
                    : [entry, ...current];
                }
                queryClient.setQueryData(['liveTonight', worldId], { shows: updated });
                return { ...prev, [worldId]: updated };
              });
              updateActivity(worldId, {
                activeShowName: incomingShow.status === 'live' ? incomingShow.name : null,
                ...(watchers !== null ? { watchers } : {}),
              });
              if (incomingShow.status === 'finished') {
                void queryClient.invalidateQueries({ queryKey: ['watchShows', worldId] });
                void queryClient.invalidateQueries({ queryKey: ['watchNews', worldId] });
              }
            }
          } else if (data.type === 'live_reaction_tally') {
            const showId = typeof data.show_id === 'string' ? data.show_id : null;
            const segmentId = typeof data.segment_id === 'string' ? data.segment_id : null;
            const reactions = (data.reactions ?? {}) as Partial<Record<LiveReaction, number>>;
            const yourReaction = (data.your_reaction ?? null) as LiveReaction | null;
            const reactionKey = typeof data.reaction === 'string' ? data.reaction : '';
            const segmentTitle = typeof data.segment_title === 'string' ? data.segment_title : 'segment';
            const showName = typeof data.show_name === 'string' ? data.show_name : null;
            const watchers = typeof data.watchers === 'number' ? data.watchers : null;

            if (showId && segmentId) {
              setLiveShowsByWorld((prev) => {
                const worldShows = prev[worldId];
                const existing = worldShows?.[showId];
                if (!existing) return prev;
                const patched: LiveShow = {
                  ...existing,
                  segments: existing.segments.map((seg) => (
                    seg.segment_id === segmentId
                      ? { ...seg, reactions, your_reaction: yourReaction }
                      : seg
                  )),
                };
                queryClient.setQueryData(['liveShow', worldId, showId], patched);
                return { ...prev, [worldId]: { ...worldShows, [showId]: patched } };
              });
              const deltaKey = `${showId}:${segmentId}`;
              setLiveReactionDeltas((prev) => ({ ...prev, [deltaKey]: (prev[deltaKey] ?? 0) + 1 }));
              const label = REACTION_LABELS[reactionKey] ?? reactionKey;
              updateActivity(worldId, {
                ...(showName ? { activeShowName: showName } : {}),
                ...(watchers !== null ? { watchers } : {}),
                lastReaction: label ? `${label} on ${segmentTitle}` : segmentTitle,
              });
            }
          } else if (data.type === 'turn_state_delta') {
            const turn = data.turn as TurnStatus | undefined;
            const summary = typeof data.summary === 'string' ? data.summary : null;
            if (turn && typeof turn.shared === 'boolean') {
              setTurnByWorld((prev) => ({ ...prev, [worldId]: turn }));
              queryClient.setQueryData(['turnStatus', worldId], turn);
              if (summary) {
                updateActivity(worldId, { lastTurnUpdate: summary });
              }
            }
          } else if (data.type === 'league_rules_delta' || data.type === 'deal_host_decided') {
            setLeagueNonceByWorld((prev) => ({ ...prev, [worldId]: (prev[worldId] ?? 0) + 1 }));
            void queryClient.invalidateQueries({ queryKey: ['leagueView', worldId] });
          } else if (data.type === 'tick') {
            if (typeof data.game_date === 'string') {
              queryClient.setQueryData<World | undefined>(['watchWorld', worldId], (prev) => (
                prev
                  ? {
                      ...prev,
                      current_game_date: data.game_date as string,
                      current_tick: typeof data.tick === 'number' ? data.tick : prev.current_tick,
                    }
                  : prev
              ));
            }
            void queryClient.invalidateQueries({ queryKey: ['watchNews', worldId] });
            void queryClient.invalidateQueries({ queryKey: ['watchShows', worldId] });
          } else if (data.type === 'show_completed') {
            void queryClient.invalidateQueries({ queryKey: ['watchShows', worldId] });
            void queryClient.invalidateQueries({ queryKey: ['watchNews', worldId] });
          }

          // Dispatch to registered hook listeners
          const listeners = listenersRef.current.get(worldId);
          if (listeners) {
            listeners.forEach((listener) => {
              listener.onMessage?.(data);
              if (data.type === 'tick') listener.onTick?.(data);
              else if (data.type === 'show_completed') listener.onShowCompleted?.(data);
            });
          }
        } catch {
          // ignore non-JSON messages
        }
      };

      socket.onclose = () => {
        stopHeartbeat();
        ws = null;
        if (worldWsRef.current === socket) worldWsRef.current = null;
        if (disposed) return;
        setWorldConnectionState('reconnecting');
        const delay = Math.min(1000 * 2 ** retryCount, 30_000);
        retryCount += 1;
        reconnectTimer = setTimeout(() => openSocket(true), delay);
      };

      socket.onerror = () => {
        stopHeartbeat();
        socket.close();
      };
    };

    openSocket(false);

    disconnectWorldRef.current = () => {
      disposed = true;
      stopHeartbeat();
      if (reconnectTimer !== undefined) clearTimeout(reconnectTimer);
      if (ws) {
        ws.onopen = null;
        ws.onclose = null;
        ws.onerror = null;
        ws.close();
      }
      if (worldWsRef.current === ws) worldWsRef.current = null;
    };
  }, [queryClient, triggerWorldSnapshotSync, updateActivity]);

  const syncActiveWorld = useCallback(() => {
    const next = worldTargetsRef.current[worldTargetsRef.current.length - 1]
      ?? routeWatchWorldIdRef.current
      ?? null;
    activeWorldIdRef.current = next;
    setActiveWorldId(next);
    connectWorld(next);
  }, [connectWorld]);

  const registerWorldTarget = useCallback((worldId: string) => {
    worldTargetsRef.current.push(worldId);
    syncActiveWorld();
    return () => {
      const idx = worldTargetsRef.current.lastIndexOf(worldId);
      if (idx !== -1) worldTargetsRef.current.splice(idx, 1);
      syncActiveWorld();
    };
  }, [syncActiveWorld]);

  const registerAlertConsumer = useCallback(() => {
    setAlertConsumers((count) => count + 1);
    return () => {
      setAlertConsumers((count) => Math.max(0, count - 1));
    };
  }, []);

  const subscribeWorldEvents = useCallback((worldId: string, listener: WorldSocketListener) => {
    let set = listenersRef.current.get(worldId);
    if (!set) {
      set = new Set();
      listenersRef.current.set(worldId, set);
    }
    set.add(listener);
    return () => {
      const current = listenersRef.current.get(worldId);
      if (!current) return;
      current.delete(listener);
      if (current.size === 0) listenersRef.current.delete(worldId);
    };
  }, []);

  // -------------------------------------------------------------------------
  // User-scoped alert stream (/ws/user)
  // -------------------------------------------------------------------------
  useEffect(() => {
    if (!token || !user) {
      setUserConnectionState('offline');
      setInboxState({ unread: 0, items: [] });
      userSeqRef.current = null;
      return;
    }
    if (alertConsumers === 0) {
      setUserConnectionState('offline');
      return;
    }

    let disposed = false;
    let ws: WebSocket | null = null;
    let retryCount = 0;
    let reconnectTimer: ReturnType<typeof setTimeout> | undefined;
    let heartbeatTimer: ReturnType<typeof setInterval> | undefined;

    const stopHeartbeat = () => {
      if (heartbeatTimer !== undefined) {
        clearInterval(heartbeatTimer);
        heartbeatTimer = undefined;
      }
    };

    void refreshNotifications();

    const connect = (isReconnect = false) => {
      if (disposed) return;
      if (isReconnect) setUserConnectionState('reconnecting');
      const socket = new WebSocket(wsUrl('/ws/user'), ['bearer', token]);
      ws = socket;

      socket.onopen = () => {
        if (disposed) {
          socket.close();
          return;
        }
        setUserConnectionState('connected');
        retryCount = 0;
        userSeqRef.current = null;
        heartbeatTimer = setInterval(() => {
          if (socket.readyState === WebSocket.OPEN) {
            socket.send(JSON.stringify({ type: 'ping' }));
          }
        }, HEARTBEAT_INTERVAL_MS);
        if (isReconnect) {
          void refreshNotifications();
        }
      };

      socket.onmessage = (event) => {
        try {
          const data = JSON.parse(event.data) as {
            type?: string;
            seq?: number;
            item?: NotificationItem;
            ids?: string[] | null;
          };
          if (data.type === 'pong' || data.type === 'connected') return;

          if (typeof data.seq === 'number') {
            const prevSeq = userSeqRef.current;
            userSeqRef.current = data.seq;
            if (prevSeq !== null && data.seq !== prevSeq + 1) {
              void refreshNotifications();
              return;
            }
          }

          if (data.type === 'notification' && data.item) {
            const pushed = data.item;
            setInboxState((prev) => {
              const next = applyInboxNotification(prev, pushed);
              queryClient.setQueryData(['notifications'], next);
              return next;
            });
          } else if (data.type === 'notifications_read') {
            setInboxState((prev) => {
              const next = applyInboxRead(prev, data.ids);
              queryClient.setQueryData(['notifications'], next);
              return next;
            });
          }
        } catch {
          // ignore malformed messages
        }
      };

      socket.onclose = () => {
        stopHeartbeat();
        ws = null;
        if (disposed) return;
        setUserConnectionState('reconnecting');
        const delay = Math.min(1000 * 2 ** retryCount, 30_000);
        retryCount += 1;
        reconnectTimer = setTimeout(() => connect(true), delay);
      };

      socket.onerror = () => {
        stopHeartbeat();
        socket.close();
      };
    };

    connect(false);

    return () => {
      disposed = true;
      stopHeartbeat();
      if (reconnectTimer !== undefined) clearTimeout(reconnectTimer);
      if (ws) {
        ws.onopen = null;
        ws.onclose = null;
        ws.onerror = null;
        ws.close();
      }
    };
  }, [token, user, alertConsumers, queryClient, refreshNotifications]);

  // -------------------------------------------------------------------------
  // Active world stream (/ws/{activeWorldId}) — sync on auth/route changes & unmount
  // -------------------------------------------------------------------------
  useEffect(() => {
    syncActiveWorld();
  }, [token, user, routeWatchWorldId, syncActiveWorld]);

  useEffect(() => () => {
    disconnectWorldRef.current?.();
    disconnectWorldRef.current = null;
    connectedWorldKeyRef.current = null;
  }, []);

  const sendWorldMessage = useCallback((msg: object) => {
    if (worldWsRef.current?.readyState === WebSocket.OPEN) {
      worldWsRef.current.send(JSON.stringify(msg));
    }
  }, []);

  const lastEvent = socketState.worldId === activeWorldId ? socketState.lastEvent : null;
  const eventLog = socketState.worldId === activeWorldId ? socketState.eventLog : [];

  const value = useMemo<RealtimeContextValue>(() => ({
    activeWorldId,
    worldConnected: worldConnectionState === 'connected',
    worldConnectionState,
    userConnected: userConnectionState === 'connected',
    userConnectionState,
    lastEvent,
    eventLog,
    inbox,
    setInbox,
    refreshNotifications,
    turnByWorld,
    setTurnForWorld,
    liveTonightByWorld,
    setLiveTonightForWorld,
    liveShowsByWorld,
    setLiveShowForWorld,
    liveReactionDeltas,
    activityByWorld,
    syncNonceByWorld,
    leagueNonceByWorld,
    registerWorldTarget,
    registerAlertConsumer,
    subscribeWorldEvents,
    sendWorldMessage,
  }), [
    activeWorldId,
    worldConnectionState,
    userConnectionState,
    lastEvent,
    eventLog,
    inbox,
    setInbox,
    refreshNotifications,
    turnByWorld,
    setTurnForWorld,
    liveTonightByWorld,
    setLiveTonightForWorld,
    liveShowsByWorld,
    setLiveShowForWorld,
    liveReactionDeltas,
    activityByWorld,
    syncNonceByWorld,
    leagueNonceByWorld,
    registerWorldTarget,
    registerAlertConsumer,
    subscribeWorldEvents,
    sendWorldMessage,
  ]);

  return <RealtimeContext.Provider value={value}>{children}</RealtimeContext.Provider>;
}

/** Returns null when a component is rendered standalone outside RealtimeProvider (e.g. unit tests). */
export function useRealtimeOptional(): RealtimeContextValue | null {
  return useContext(RealtimeContext);
}

export function useRealtime(): RealtimeContextValue {
  const ctx = useContext(RealtimeContext);
  if (!ctx) throw new Error('useRealtime must be used within RealtimeProvider');
  return ctx;
}
