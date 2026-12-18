/**
 * React hook for WebSocket connection to a game world.
 *
 * Provides:
 *  - Real-time event stream from the server (ticks, show completions, etc.)
 *  - Auto-reconnect with exponential backoff
 *  - Callback-based event handling so consumers can react to specific event types
 */

import { useEffect, useRef, useState, useCallback } from 'react';
import { useAuth } from '../context/AuthContext';
import { useRealtimeOptional } from '../context/RealtimeContext';

// Must stay below the server's 60-second heartbeat timeout.
const HEARTBEAT_INTERVAL_MS = 25_000;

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
  const [socketState, setSocketState] = useState<{
    worldId: string | null;
    lastEvent: WorldEvent | null;
    eventLog: WorldEvent[];
  }>({ worldId: null, lastEvent: null, eventLog: [] });
  const wsRef = useRef<WebSocket | null>(null);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  const heartbeatCleanup = useRef<(() => void) | undefined>(undefined);
  const retryCount = useRef(0);
  const optionsRef = useRef(options);
  optionsRef.current = options;

  // When inside RealtimeProvider, reuse the shared /ws/{worldId} socket.
  useEffect(() => {
    if (!registerWorldTarget || !subscribeWorldEvents || !worldId) return;
    const unregisterTarget = registerWorldTarget(worldId);
    const unsubscribe = subscribeWorldEvents(worldId, {
      onMessage: (event) => optionsRef.current.onMessage?.(event),
      onTick: (event) => optionsRef.current.onTick?.(event),
      onShowCompleted: (event) => optionsRef.current.onShowCompleted?.(event),
      onReconnect: () => optionsRef.current.onReconnect?.(),
    });
    return () => {
      unsubscribe();
      unregisterTarget();
    };
  }, [registerWorldTarget, subscribeWorldEvents, worldId]);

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
        if (data.type !== 'pong') {
          setSocketState(prev => ({
            worldId,
            lastEvent: data,
            eventLog: [data, ...(prev.worldId === worldId ? prev.eventLog : [])].slice(0, 200),
          }));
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
  }, [hasRealtime, worldId, token]);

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
      connected: matches && realtime.worldConnected,
      lastEvent: matches ? realtime.lastEvent : null,
      eventLog: matches ? realtime.eventLog : [],
      send,
    };
  }

  const lastEvent = socketState.worldId === worldId ? socketState.lastEvent : null;
  const eventLog = socketState.worldId === worldId ? socketState.eventLog : [];

  return { connected, lastEvent, eventLog, send };
}
