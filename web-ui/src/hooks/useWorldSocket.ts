/**
 * React hook for WebSocket connection to a game world.
 *
 * Provides:
 *  - Real-time event stream from the server (ticks, show completions, etc.)
 *  - Auto-reconnect with exponential backoff
 *  - Callback-based event handling so consumers can react to specific event types
 */

import { useEffect, useRef, useState, useCallback, useSyncExternalStore } from 'react';
import { useAuth } from '../context/AuthContext';
import { useRealtimeOptional } from '../context/RealtimeContext';

// Must stay below the server's 60-second heartbeat timeout.
const HEARTBEAT_INTERVAL_MS = 25_000;
const MAX_EVENT_LOG_SIZE = 200;

export interface WorldEvent {
  type: string;
  world_id?: string;
  game_date?: string;
  tick?: number;
  seq?: number;
  events?: string[];
  description?: string;
  auto?: boolean;
  [key: string]: unknown;
}

export interface WorldEventStore {
  subscribeEventLog: (listener: () => void) => () => void;
  getEventLog: () => WorldEvent[];
  subscribeAdvanceEvent: (listener: () => void) => () => void;
  getLastAdvanceEvent: () => WorldEvent | null;
  getLastEvent: () => WorldEvent | null;
  getWorldId: () => string | null;
  push: (eventWorldId: string | null, event: WorldEvent) => void;
  reset: (nextWorldId: string | null) => void;
}

const EMPTY_EVENTS: WorldEvent[] = [];
const noopSubscribe = () => () => {};
const getEmptyEvents = () => EMPTY_EVENTS;
const getNullEvent = () => null;

export function createWorldEventStore(initialWorldId: string | null): WorldEventStore {
  let worldId: string | null = initialWorldId;
  let eventLog: WorldEvent[] = EMPTY_EVENTS;
  let lastEvent: WorldEvent | null = null;
  let lastAdvanceEvent: WorldEvent | null = null;

  const eventLogListeners = new Set<() => void>();
  const advanceListeners = new Set<() => void>();

  const notifyEventLog = () => {
    for (const listener of eventLogListeners) listener();
  };

  const notifyAdvance = () => {
    for (const listener of advanceListeners) listener();
  };

  return {
    subscribeEventLog: (listener) => {
      eventLogListeners.add(listener);
      return () => {
        eventLogListeners.delete(listener);
      };
    },
    getEventLog: () => eventLog,
    subscribeAdvanceEvent: (listener) => {
      advanceListeners.add(listener);
      return () => {
        advanceListeners.delete(listener);
      };
    },
    getLastAdvanceEvent: () => lastAdvanceEvent,
    getLastEvent: () => lastEvent,
    getWorldId: () => worldId,
    push: (eventWorldId, event) => {
      const prevAdvance = lastAdvanceEvent;
      if (worldId !== eventWorldId) {
        worldId = eventWorldId;
        eventLog = [event];
        lastEvent = event;
        lastAdvanceEvent = event.type === 'advance' ? event : null;
      } else {
        eventLog = [event, ...eventLog].slice(0, MAX_EVENT_LOG_SIZE);
        lastEvent = event;
        if (event.type === 'advance') {
          lastAdvanceEvent = event;
        }
      }
      notifyEventLog();
      if (event.type === 'advance' || prevAdvance !== lastAdvanceEvent) {
        notifyAdvance();
      }
    },
    reset: (nextWorldId) => {
      const hadEvents = eventLog.length > 0 || lastEvent !== null;
      const hadAdvance = lastAdvanceEvent !== null;
      if (worldId === nextWorldId && !hadEvents && !hadAdvance) return;
      worldId = nextWorldId;
      eventLog = EMPTY_EVENTS;
      lastEvent = null;
      lastAdvanceEvent = null;
      if (hadEvents) notifyEventLog();
      if (hadAdvance) notifyAdvance();
    },
  };
}

export function useWorldEventLog(store?: WorldEventStore | null): WorldEvent[] {
  return useSyncExternalStore(
    store ? store.subscribeEventLog : noopSubscribe,
    store ? store.getEventLog : getEmptyEvents,
    getEmptyEvents,
  );
}

export function useLatestAdvanceEvent(store?: WorldEventStore | null): WorldEvent | null {
  return useSyncExternalStore(
    store ? store.subscribeAdvanceEvent : noopSubscribe,
    store ? store.getLastAdvanceEvent : getNullEvent,
    getNullEvent,
  );
}

interface UseWorldSocketOptions {
  /** Called on every incoming message */
  onMessage?: (event: WorldEvent) => void;
  /** Called specifically on tick events */
  onTick?: (event: WorldEvent) => void;
  /** Called when a show completes */
  onShowCompleted?: (event: WorldEvent) => void;
  /** Called after an automatic reconnect opens successfully */
  onReconnect?: () => void;
  /** Auto-reconnect (default true) */
  reconnect?: boolean;
}

export function useWorldSocket(worldId: string | null, options: UseWorldSocketOptions = {}) {
  const realtime = useRealtimeOptional();
  const hasRealtime = realtime !== null;
  const registerWorldTarget = realtime?.registerWorldTarget;
  const subscribeWorldEvents = realtime?.subscribeWorldEvents;
  const sendWorldMessage = realtime?.sendWorldMessage;
  const { token } = useAuth();
  const [connected, setConnected] = useState(false);
  const [eventStore] = useState<WorldEventStore>(() => createWorldEventStore(worldId));
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const heartbeatCleanup = useRef<(() => void) | undefined>(undefined);
  const retryCount = useRef(0);
  const optionsRef = useRef(options);
  optionsRef.current = options;

  useEffect(() => {
    eventStore.reset(worldId);
  }, [eventStore, worldId]);
  // When inside RealtimeProvider, reuse the shared /ws/{worldId} socket.
  useEffect(() => {
    if (!registerWorldTarget || !subscribeWorldEvents || !worldId) return;
    const unregisterTarget = registerWorldTarget(worldId);
    const unsubscribe = subscribeWorldEvents(worldId, {
      onMessage: (event) => { eventStore.push(worldId, event); optionsRef.current.onMessage?.(event); },
      onTick: (event) => optionsRef.current.onTick?.(event),
      onShowCompleted: (event) => optionsRef.current.onShowCompleted?.(event),
      onReconnect: () => optionsRef.current.onReconnect?.(),
    });
    return () => {
      unsubscribe();
      unregisterTarget();
    };
  }, [registerWorldTarget, subscribeWorldEvents, worldId, eventStore]);

  const connect = useCallback((isReconnect = false) => {
    if (hasRealtime || !worldId || !token) return;

    // Build WebSocket URL relative to current host. Browsers can't set an
    // Authorization header on the handshake, so the token rides in the
    // subprotocol list, which keeps it out of URLs and access logs.
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const host = window.location.host;
    const url = `${protocol}//${host}/ws/${worldId}`;

    const ws = new WebSocket(url, ['bearer', token]);
    wsRef.current = ws;
    let heartbeatTimer: ReturnType<typeof setInterval> | undefined;
    const stopHeartbeat = () => clearInterval(heartbeatTimer);
    heartbeatCleanup.current = stopHeartbeat;

    ws.onopen = () => {
      setConnected(true);
      retryCount.current = 0;
      heartbeatTimer = setInterval(() => {
        if (ws.readyState === WebSocket.OPEN) {
          ws.send(JSON.stringify({ type: 'ping' }));
        }
      }, HEARTBEAT_INTERVAL_MS);
      if (isReconnect) optionsRef.current.onReconnect?.();
    };

    ws.onmessage = (e) => {
      try {
        const data: WorldEvent = JSON.parse(e.data);
        if (data.type !== 'pong' && eventStore.getWorldId() === worldId) {
          eventStore.push(worldId, data);
        }

        // Dispatch to callbacks
        optionsRef.current.onMessage?.(data);

        if (data.type === 'tick') {
          optionsRef.current.onTick?.(data);
        } else if (data.type === 'show_completed') {
          optionsRef.current.onShowCompleted?.(data);
        }
      } catch {
        // ignore non-JSON messages
      }
    };

    ws.onclose = () => {
      stopHeartbeat();
      setConnected(false);
      wsRef.current = null;

      if (optionsRef.current.reconnect !== false) {
        const delay = Math.min(1000 * 2 ** retryCount.current, 30000);
        retryCount.current++;
        reconnectTimer.current = setTimeout(() => connect(true), delay);
      }
    };

    ws.onerror = () => {
      stopHeartbeat();
      ws.close();
    };
  }, [worldId, token, eventStore, hasRealtime]);

  useEffect(() => {
    if (hasRealtime) return;
    connect();
    return () => {
      heartbeatCleanup.current?.();
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current);
      if (wsRef.current) {
        wsRef.current.onopen = null;
        wsRef.current.onclose = null; // prevent reconnect on intentional close
        wsRef.current.close();
      }
    };
  }, [hasRealtime, connect]);

  const send = useCallback((msg: object) => {
    if (sendWorldMessage) {
      sendWorldMessage(msg);
      return;
    }
    if (wsRef.current?.readyState === WebSocket.OPEN) {
      wsRef.current.send(JSON.stringify(msg));
    }
  }, [sendWorldMessage]);

  if (realtime) {
    const matches = worldId !== null && realtime.activeWorldId === worldId;
    return {
      eventStore,
      connected: matches && realtime.worldConnected,
      lastEvent: matches ? realtime.lastEvent : null,
      eventLog: matches ? realtime.eventLog : [],
      send,
    };
  }

  return {
    connected,
    eventStore,
    send,
    get lastEvent() {
      return eventStore.getWorldId() === worldId ? eventStore.getLastEvent() : null;
    },
    get eventLog() {
      return eventStore.getWorldId() === worldId ? eventStore.getEventLog() : EMPTY_EVENTS;
    },
  };
}
